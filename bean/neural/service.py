"""BEAN neural learning service: wake learning, sleep consolidation, evidence.

One SQLite file holds three things:

1. ``neural_experience`` - append-only, SHA-identified experience: Q-learning
   transitions grouped by episode, and recall-usefulness feedback events.
   Each episode/event is deterministically assigned to ``train`` or
   ``holdout`` (about 20%) by hashing its identifier. Holdout data is NEVER
   trained on; it exists so promotion can be measured honestly.
2. The existing SHA-256-chained BEAN ``Journal`` (``bean.optimization.autodev``)
   storing every *promoted* network checkpoint, compressed with the existing
   ``sponge_codec`` and scored with the existing ``score_memory``.
3. ``neural_consolidations`` - every sleep cycle's decision, including
   rejections and insufficient-evidence outcomes. Failures are kept.

Awake: ``choose``/``feedback`` and ``recall``/``recall_feedback`` learn online
into a *working* model. That learning is provisional.
Asleep: ``consolidate`` replays all retained training experience into a
candidate, measures it against the incumbent on holdout data and promotes it
only if it is better on at least 30 held-out samples. Otherwise BEAN reverts to
the last verified model. Restart loads the last promoted checkpoint.

Nothing here verifies that host-reported rewards or "helpful" labels are true.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time

from bean.optimization.autodev import Journal
from bean.optimization.sponge_codec import pack, unpack
from bean.optimization.sponge_td import score_memory
from bean.neural.q_network import NeuralQ
from bean.neural.recall import LearnedRecall, lexical_score

SCHEMA = "bean.neural.service.v1"
Q_OBJECTIVE = "bean.neural.q.checkpoint.v1"
RECALL_OBJECTIVE = "bean.neural.recall.checkpoint.v1"
MIN_HOLDOUT = 30


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def split_for(identifier, holdout_fraction=0.2):
    h = int(hashlib.sha256(("split:" + identifier).encode()).hexdigest()[:8], 16)
    return "holdout" if (h % 10000) < holdout_fraction * 10000 else "train"


def discounted_returns(rewards, gamma):
    out, g = [], 0.0
    for r in reversed(rewards):
        g = r + gamma * g
        out.append(g)
    return out[::-1]


class NeuralLearningService:
    def __init__(self, path, *, q_config=None, recall_config=None, seed=0,
                 holdout_fraction=0.2, replay_limit=20000):
        self.journal = Journal(path)
        self.db = self.journal.db
        self.seed, self.holdout_fraction = seed, holdout_fraction
        self.replay_limit = replay_limit
        self.q_config = dict(q_config or {})
        self.recall_config = dict(recall_config or {})
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS neural_experience (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL, domain TEXT NOT NULL, group_id TEXT NOT NULL,
                split TEXT NOT NULL, payload TEXT NOT NULL,
                sha256 TEXT NOT NULL UNIQUE,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS neural_domains (
                domain TEXT PRIMARY KEY, actions TEXT NOT NULL)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS neural_consolidations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL, domain TEXT NOT NULL, decision TEXT NOT NULL,
                result TEXT NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        self._q = {}            # domain -> {"working": NeuralQ, "promoted_state": dict|None}
        self._episodes = {}
        self._recall_working = None
        self._recall_promoted = None
        self._restore()

    # ------------------------------------------------------------- restore
    def _restore(self):
        for row in self.db.execute("SELECT domain, actions FROM neural_domains"):
            self._q[row[0]] = {"working": None, "promoted": None,
                               "actions": tuple(json.loads(row[1]))}
        for event in self.journal.events(Q_OBJECTIVE):
            slot = self._q.get(event["domain"])
            if slot is not None:
                slot["promoted"] = unpack(event["memory"])
        for slot in self._q.values():
            slot["working"] = self._new_q(slot["actions"], slot["promoted"])
        rows = self.journal.events(RECALL_OBJECTIVE)
        if rows:
            self._recall_promoted = unpack(rows[-1]["memory"])
        self._recall_working = self._new_recall(self._recall_promoted)

    def _new_q(self, actions, state=None):
        if state is not None:
            q = NeuralQ.from_state(state, seed=self.seed)
            q.epsilon = self.q_config.get("epsilon", q.epsilon)
            return q
        return NeuralQ(actions, seed=self.seed, **self.q_config)

    def _new_recall(self, state=None):
        if state is not None:
            return LearnedRecall.from_state(state, seed=self.seed)
        return LearnedRecall(seed=self.seed, **self.recall_config)

    def _record(self, kind, domain, group_id, split, payload):
        body = {"kind": kind, "domain": domain, "group_id": group_id, "payload": payload}
        digest = _sha(body)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO neural_experience(kind,domain,group_id,split,payload,sha256)"
                " VALUES (?,?,?,?,?,?)",
                (kind, domain, group_id, split, _canonical(payload), digest))
        return digest

    # ------------------------------------------------------------ Q: awake
    def _slot(self, domain, actions):
        slot = self._q.get(domain)
        if slot is None:
            if not actions:
                raise ValueError("first use of a domain must declare its actions")
            actions = tuple(actions)
            with self.db:
                self.db.execute("INSERT INTO neural_domains(domain, actions) VALUES (?,?)",
                                (domain, json.dumps(list(actions))))
            slot = {"actions": actions, "promoted": None,
                    "working": self._new_q(actions)}
            self._q[domain] = slot
        elif actions and tuple(actions) != slot["actions"]:
            raise ValueError("domain action set mismatch")
        return slot

    def choose(self, *, episode_id, domain, state, legal_actions=None, actions=None,
               explore=True):
        if not isinstance(domain, str) or not domain.strip():
            raise ValueError("nonempty domain required")
        if not isinstance(episode_id, str) or not episode_id.strip():
            raise ValueError("nonempty episode_id required")
        slot = self._slot(domain, actions)
        ep = self._episodes.get(episode_id)
        if ep is None:
            if len(self._episodes) >= 256:
                raise ValueError("too many active episodes")
            ep = {"domain": domain, "split": split_for(f"q:{domain}:{episode_id}",
                                                       self.holdout_fraction),
                  "pending": None, "t": 0}
            self._episodes[episode_id] = ep
        if ep["domain"] != domain:
            raise ValueError("episode domain mismatch")
        if ep["pending"] is not None:
            raise ValueError("feedback required before next choice")
        q = slot["working"]
        # Holdout episodes act greedily so their returns measure the policy.
        action = q.choose(state, legal=legal_actions,
                          explore=explore and ep["split"] == "train")
        ep["pending"] = (state, action, legal_actions)
        return {"schema": SCHEMA, "episode_id": episode_id, "domain": domain,
                "action": slot["actions"][action], "action_index": action,
                "split": ep["split"], "model": "promoted" if slot["promoted"] else "untrained_or_provisional",
                "q_values": [round(v, 6) for v in q.values(state)],
                "ground_truth_verified": False}

    def feedback(self, *, episode_id, reward, next_state=None, done=False,
                 next_legal_actions=None):
        ep = self._episodes.get(episode_id)
        if ep is None or ep["pending"] is None:
            raise ValueError("no uncredited choice for episode")
        if type(done) is not bool:
            raise ValueError("done must be boolean")
        if type(reward) not in (int, float) or not math.isfinite(reward):
            raise ValueError("finite reward required")
        state, action, legal = ep["pending"]
        slot = self._q[ep["domain"]]
        q = slot["working"]
        legal_next = None
        if not done and next_legal_actions is not None:
            legal_next = q._legal(next_legal_actions)
        self._record("q", ep["domain"], episode_id, ep["split"], {
            "t": ep["t"], "state": state, "action": action, "reward": reward,
            "next_state": next_state, "done": done, "legal_next": legal_next})
        learned = ep["split"] == "train"
        if learned:
            q.observe(state, action, reward, next_state, done, legal_next=legal_next)
        ep["pending"] = None
        ep["t"] += 1
        if done:
            del self._episodes[episode_id]
        return {"schema": SCHEMA, "recorded": True, "learned_online": learned,
                "split": ep["split"], "gradient_updates": q.updates,
                "reward_origin": "host_reported_unverified"}

    # ----------------------------------------------------- recall: awake
    def recall(self, *, query, candidates, limit=6, explore=0):
        """candidates: [{"memory_id", "text"}]. Uses lexical until promoted.

        ``explore`` > 0 also returns that many top suggestions from the
        provisional working model, clearly labelled. Showing BEAN's own
        suggestions and receiving feedback on them is how it learns from its
        mistakes (hard negatives); lexical-only feedback cannot teach it that
        a matching paraphrase about the wrong subject is wrong.
        """
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query required")
        pairs = [(c["memory_id"], c["text"]) for c in candidates]
        if self._recall_promoted is None:
            ranked = sorted(({"memory_id": m, "score": lexical_score(query, t),
                              "lexical": lexical_score(query, t)} for m, t in pairs),
                            key=lambda r: (-r["score"], str(r["memory_id"])))[:limit]
            mode = "lexical_baseline_no_promoted_model"
        else:
            ranked = self._recall_working.rank(query, pairs, limit=limit)
            mode = "learned_promoted"
        out = {"schema": SCHEMA, "mode": mode, "results": ranked,
               "truth_verified": False}
        if type(explore) is not int or not 0 <= explore <= 12:
            raise ValueError("explore must be 0..12")
        if explore:
            # Half BEAN's own provisional suggestions (learn from mistakes),
            # half seeded-random memories (corrects the bias of only ever
            # getting feedback on memories a retriever already favoured).
            shown = {r["memory_id"] for r in ranked}
            own = [r for r in self._recall_working.rank(query, pairs)
                   if r["memory_id"] not in shown][:(explore + 1) // 2]
            taken = shown | {r["memory_id"] for r in own}
            rest = [p for p in pairs if p[0] not in taken]
            rng = __import__("random").Random(_sha({"q": query, "n": len(pairs)}))
            rand = rng.sample(rest, min(len(rest), explore - len(own)))
            out["exploration"] = own + [{"memory_id": m, "score": None,
                                         "lexical": lexical_score(query, t),
                                         "source": "random_exploration"} for m, t in rand]
            out["exploration_status"] = "provisional_working_model_and_random_unverified"
        return out

    def recall_feedback(self, *, query, shown, helpful):
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query required")
        if not isinstance(shown, list) or len(shown) < 2:
            raise ValueError("feedback needs at least two shown memories")
        ids = [c["memory_id"] for c in shown]
        if len(set(map(str, ids))) != len(ids) or not all(isinstance(c.get("text"), str) for c in shown):
            raise ValueError("shown memories need unique ids and text")
        helpful = list(helpful)
        if not helpful or any(h not in ids for h in helpful) or len(helpful) == len(ids):
            raise ValueError("helpful must be a nonempty strict subset of shown ids")
        event = {"query": query, "shown": [{"memory_id": c["memory_id"], "text": c["text"]} for c in shown],
                 "helpful": helpful}
        group = _sha(event)
        split = split_for("recall:" + group, self.holdout_fraction)
        self._record("recall", "recall", group, split, event)
        learned = split == "train"
        if learned:
            self._recall_working.train_pairs(LearnedRecall.pairs_from_feedback(event))
        return {"schema": SCHEMA, "recorded": True, "split": split,
                "learned_online": learned, "event_sha256": group}

    # ---------------------------------------------------------- experience
    def _experience(self, kind, domain, split):
        rows = self.db.execute(
            "SELECT group_id, payload FROM neural_experience WHERE kind=? AND domain=? AND split=?"
            " ORDER BY id DESC LIMIT ?", (kind, domain, split, self.replay_limit)).fetchall()
        return [(r[0], json.loads(r[1])) for r in reversed(rows)]

    def _episodes_of(self, rows):
        eps = {}
        for group, payload in rows:
            eps.setdefault(group, []).append(payload)
        return {g: sorted(v, key=lambda p: p["t"]) for g, v in eps.items()
                if v and any(p["done"] for p in v)}

    # --------------------------------------------------------------- sleep
    def consolidate(self, *, kind, domain=None, epochs=6):
        """Replay -> candidate -> holdout comparison -> promote or reject."""
        if type(epochs) is not int or not 1 <= epochs <= 50:
            raise ValueError("epochs must be 1..50")
        started = time.time()
        if kind == "q":
            result = self._consolidate_q(domain, epochs)
        elif kind == "recall":
            result = self._consolidate_recall(epochs)
        else:
            raise ValueError("kind must be 'q' or 'recall'")
        result["seconds"] = round(time.time() - started, 3)
        with self.db:
            self.db.execute(
                "INSERT INTO neural_consolidations(kind, domain, decision, result) VALUES (?,?,?,?)",
                (kind, domain or "recall", result["decision"], _canonical(result)))
        return result

    def _gate(self, objective, domain, incumbent, candidate, samples, evidence, model_state):
        evaluation_sha = _sha(evidence)
        base = {"schema": SCHEMA, "objective": objective, "domain": domain,
                "holdout_samples": samples, "incumbent_metric": incumbent,
                "candidate_metric": candidate, "evaluation_sha256": evaluation_sha,
                "verification": "host_labels_unverified_holdout_measured_by_bean"}
        if samples < MIN_HOLDOUT:
            return {**base, "decision": "insufficient_holdout_evidence",
                    "promoted": False, "required_holdout_samples": MIN_HOLDOUT}
        quality = score_memory(baseline=incumbent, candidate=candidate, samples=samples,
                               evaluation_sha256=evaluation_sha)
        if not quality["promotable"]:
            return {**base, "decision": "rejected_not_better", "promoted": False,
                    "quality": quality}
        memory = pack(model_state)
        iteration = len(self.journal.events(objective))
        tip = self.journal.append({"objective": objective, "iteration": iteration,
                                   "domain": domain, "quality": quality,
                                   "evidence_sha256": evaluation_sha, "memory": memory})
        return {**base, "decision": "promoted", "promoted": True, "quality": quality,
                "journal_tip": tip, "memory_mnemonic": memory["mnemonic"]}

    def _consolidate_q(self, domain, epochs):
        slot = self._q.get(domain)
        if slot is None:
            raise ValueError("unknown domain")
        train = self._episodes_of(self._experience("q", domain, "train"))
        hold = self._episodes_of(self._experience("q", domain, "holdout"))
        incumbent = self._new_q(slot["actions"], slot["promoted"])
        # Continue from awake learning (see _consolidate_recall).
        candidate = NeuralQ.from_state(slot["working"].to_state(), seed=self.seed)
        candidate.epsilon = 0.0
        transitions = []
        for ep in train.values():
            for p in ep:
                transitions.append((candidate.encode(p["state"]), p["action"], float(p["reward"]),
                                    None if p["done"] else candidate.encode(p["next_state"]),
                                    p["done"], None if p["done"] else tuple(
                                        p["legal_next"] or range(len(slot["actions"])))))
        rng = candidate.rng
        for _ in range(epochs):
            rng.shuffle(transitions)
            for i in range(0, len(transitions), candidate.batch):
                candidate.train_batch(transitions[i:i + candidate.batch])

        def mse(model):
            err, n = 0.0, 0
            for ep in hold.values():
                for p, g in zip(ep, discounted_returns([x["reward"] for x in ep], model.gamma)):
                    err += (model.values(p["state"])[p["action"]] - g) ** 2
                    n += 1
            return err / max(1, n), n

        inc_mse, n = mse(incumbent)
        cand_mse, _ = mse(candidate)
        evidence = {"domain": domain, "holdout_episodes": sorted(hold),
                    "incumbent_mse": inc_mse, "candidate_mse": cand_mse,
                    "train_transitions": len(transitions), "epochs": epochs}
        # score_memory treats higher as better: compare negated error.
        result = self._gate(Q_OBJECTIVE, domain, -inc_mse, -cand_mse, n, evidence,
                            candidate.to_state())
        result.update({"metric": "negated_holdout_return_prediction_mse",
                       "metric_scope": "policy_evaluation_not_control_return",
                       "train_transitions": len(transitions),
                       "holdout_episodes": len(hold)})
        if result["promoted"]:
            slot["promoted"] = candidate.to_state()
            slot["working"] = self._new_q(slot["actions"], slot["promoted"])
        else:
            # Provisional awake learning that failed verification is discarded.
            slot["working"] = self._new_q(slot["actions"], slot["promoted"])
        return result

    def _consolidate_recall(self, epochs):
        train = [p for _, p in self._experience("recall", "recall", "train")]
        hold = [p for _, p in self._experience("recall", "recall", "holdout")]
        # Sleep continues from the awake working model (which already holds
        # online learning) rather than restarting from the last checkpoint;
        # fit() early-stops and epoch 0 counts, so replay cannot make the
        # candidate worse on its validation slice. (Lab031 run 1 restarted
        # from the checkpoint and discarded awake learning - preserved.)
        candidate = LearnedRecall.from_state(
            self._recall_working.to_state(include_optimizer=True), seed=self.seed)
        pairs = [x for e in train for x in LearnedRecall.pairs_from_feedback(e)]
        fit_report = candidate.fit(train, max_epochs=epochs) if pairs else None
        if self._recall_promoted is None:
            inc = LearnedRecall.evaluate(lexical_score, hold)
            incumbent_name = "lexical_baseline"
        else:
            inc_model = self._new_recall(self._recall_promoted)
            inc = LearnedRecall.evaluate(inc_model.score, hold)
            incumbent_name = "previous_promoted_model"
        cand = LearnedRecall.evaluate(candidate.score, hold)
        evidence = {"holdout_event_count": len(hold), "incumbent": incumbent_name,
                    "incumbent_eval": inc, "candidate_eval": cand,
                    "train_events": len(train), "train_pairs": len(pairs),
                    "max_epochs": epochs, "fit": fit_report}
        result = self._gate(RECALL_OBJECTIVE, "recall", 100 * inc["hit_at_1"],
                            100 * cand["hit_at_1"], len(hold), evidence, candidate.to_state())
        result.update({"metric": "holdout_hit_at_1_percent", "incumbent": incumbent_name,
                       "incumbent_eval": inc, "candidate_eval": cand,
                       "train_events": len(train), "train_pairs": len(pairs),
                       "fit": fit_report})
        if result["promoted"]:
            self._recall_promoted = candidate.to_state()
        self._recall_working = self._new_recall(self._recall_promoted)
        return result

    # -------------------------------------------------------------- status
    def history(self, limit=20):
        rows = self.db.execute(
            "SELECT kind, domain, decision, result, recorded_at FROM neural_consolidations"
            " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [{"kind": r[0], "domain": r[1], "decision": r[2],
                 "result": json.loads(r[3]), "recorded_at": r[4]} for r in rows]

    def status(self):
        counts = {f"{r[0]}:{r[1]}": r[2] for r in self.db.execute(
            "SELECT kind, split, COUNT(*) FROM neural_experience GROUP BY kind, split")}
        return {"schema": SCHEMA, "engine": "stdlib_sparse_mlp",
                "q_domains": {d: {"actions": list(s["actions"]),
                                  "promoted": s["promoted"] is not None,
                                  "working_gradient_updates": s["working"].updates}
                              for d, s in self._q.items()},
                "recall_promoted": self._recall_promoted is not None,
                "experience": counts,
                "checkpoints": {"q": len(self.journal.events(Q_OBJECTIVE)),
                                "recall": len(self.journal.events(RECALL_OBJECTIVE))},
                "consolidations": self.db.execute(
                    "SELECT COUNT(*) FROM neural_consolidations").fetchone()[0],
                "dependencies": "python_standard_library_only",
                "llm_weights_trained": False, "external_actions": False,
                "labels_and_rewards_verified": False}

    def close(self):
        self.journal.close()


def claim_candidates(conn, query, *, pool_limit=400):
    """Candidate memories from BEAN's canonical ``world_claims`` table.

    Union of the existing lexical focused recall (so nothing the baseline
    would find is lost) and the most recent active claims (so the learned
    model can surface memories that share no words with the question).
    """
    from bean.memory.focused_recall import recall_focused_claims
    found = {}
    for row in recall_focused_claims(conn, query, limit=12):
        found[row["claim_id"]] = row["content"]
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='world_claims'").fetchone()
    if has_table:
        for row in conn.execute(
                "SELECT claim_id, content FROM world_claims WHERE active=1"
                " ORDER BY id DESC LIMIT ?", (int(pool_limit),)):
            found.setdefault(row[0], row[1])
    return [{"memory_id": k, "text": v} for k, v in found.items()]


def register_neural_handlers(inbox, service, *, claims_conn=None):
    """Expose the service through BEAN's existing command inbox.

    ``claims_conn``: optional zero-argument callable returning the canonical
    memory SQLite connection; enables ``neural_recall_claims``.
    """
    inbox.register("neural_choose", lambda msg, _: service.choose(**msg.args))
    inbox.register("neural_feedback", lambda msg, _: service.feedback(**msg.args))
    inbox.register("neural_recall", lambda msg, _: service.recall(**msg.args))
    inbox.register("neural_recall_feedback", lambda msg, _: service.recall_feedback(**msg.args))
    inbox.register("neural_consolidate", lambda msg, _: service.consolidate(**msg.args))
    inbox.register("neural_history", lambda msg, _: service.history(**msg.args))
    inbox.register("neural_status", lambda msg, _: service.status())
    if claims_conn is not None:
        def recall_claims(msg, _):
            args = dict(msg.args)
            query = args.pop("query")
            return service.recall(query=query, candidates=claim_candidates(
                claims_conn(), query, pool_limit=args.pop("pool_limit", 400)), **args)
        inbox.register("neural_recall_claims", recall_claims)
    return inbox
