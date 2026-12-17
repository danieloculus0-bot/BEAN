"""BEAN neural learning service v2: exactly-once credit, honest model states,
full-store promotion and live decision-outcome evaluation.

Review findings on v1 (PR #603) that this version corrects
----------------------------------------------------------
* v1 retrained on identical feedback even though the database deduplicated
  it. v2 credits each experience to a model lineage exactly once
  (``neural_credit_v2``), including across process restarts.
* v1 labelled a mutable working model "promoted". v2 serves only checkpointed
  weights and reports three states by weight digest:
  ``provisional`` (awake updates not yet consolidated),
  ``consolidated`` (passed the promotion gate),
  ``verified`` (additionally passed an independent final evaluation recorded
  for exactly those weights).
* v1 grouped Q transitions by caller episode id; reusing an id silently merged
  unrelated transitions. v2 keys episodes internally, refuses reuse of a used
  id and marks episodes interrupted by a restart, never resuming them.
* v1's recall gate ranked only the memories previously shown to BEAN, which
  Lab031 proved can approve a model that is worse on the full store. v2 ranks
  each promotion question against the full known corpus and requires a paired
  lower confidence bound above zero.
* v1 re-used one holdout for every decision. v2 keeps four disjoint splits
  (train / dev / promotion / final). Each promotion question is consumed by the
  first decision that uses it; the final split is never used by the service,
  and every read of it is logged.
* v1 promoted NeuralQ on return *prediction* error. v2 stages a candidate and
  promotes only after live A/B episodes show higher cumulative return.

Lineage
-------
experience (SHA) -> credit row (digest before/after, update count) -> checkpoint
(parent lineage, trained-through sequence, SHA of the training-experience
list, evaluation evidence SHA) -> optional verification record.
``lineage()`` returns it.

Host-reported rewards and "helpful" labels are still not verified by BEAN.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import time

from bean.optimization.autodev import Journal
from bean.optimization.sponge_codec import pack, unpack
from bean.optimization.sponge_td import score_memory
from bean.neural.q_network import NeuralQ
from bean.neural.recall import LearnedRecall, lexical_score

SCHEMA = "bean.neural.service.v2"
Q_OBJECTIVE = "bean.neural.q.checkpoint.v2"
Q_STAGED = "bean.neural.q.staged.v2"
RECALL_OBJECTIVE = "bean.neural.recall.checkpoint.v2"
VERIFY_OBJECTIVE = "bean.neural.verification.v2"
RECALL_SPLITS = (("train", 0.60), ("dev", 0.15), ("promotion", 0.15), ("final", 0.10))
Q_SPLITS = (("train", 0.70), ("promotion", 0.20), ("final", 0.10))
MIN_PROMOTION = 30
MIN_AB_EPISODES = 30


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def split_for(identifier, splits=RECALL_SPLITS):
    h = int(hashlib.sha256(("split:" + identifier).encode()).hexdigest()[:8], 16) % 10000
    edge = 0.0
    for name, fraction in splits:
        edge += fraction * 10000
        if h < edge:
            return name
    return splits[-1][0]


def paired_lower_bound(diffs, *, seed, draws=2000):
    """One-sided 95% bootstrap lower bound of the mean of paired differences."""
    if not diffs:
        return None
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(draws))
    return means[int(0.05 * draws)]


def unpaired_lower_bound(a, b, *, seed, draws=2000):
    """One-sided 95% bootstrap lower bound of mean(a) - mean(b)."""
    rng = random.Random(seed)
    out = []
    for _ in range(draws):
        ra = [a[rng.randrange(len(a))] for _ in a]
        rb = [b[rng.randrange(len(b))] for _ in b]
        out.append(sum(ra) / len(ra) - sum(rb) / len(rb))
    out.sort()
    return out[int(0.05 * draws)]


class NeuralLearningService:
    def __init__(self, path, *, q_config=None, recall_config=None, seed=0):
        self.journal = Journal(path)
        self.db = self.journal.db
        self.seed = seed
        self.q_config = dict(q_config or {})
        self.recall_config = dict(recall_config or {})
        self.notes = []
        with self.db:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS neural_experience_v2 (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL, domain TEXT NOT NULL, group_key TEXT NOT NULL,
                split TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS neural_credit_v2 (
                experience_sha TEXT NOT NULL, lineage TEXT NOT NULL, kind TEXT NOT NULL,
                domain TEXT NOT NULL, applied_order INTEGER NOT NULL,
                digest_before TEXT NOT NULL, digest_after TEXT NOT NULL,
                updates_after INTEGER NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (experience_sha, lineage));
            CREATE TABLE IF NOT EXISTS neural_domains_v2 (
                domain TEXT PRIMARY KEY, actions TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS neural_episodes_v2 (
                episode_key TEXT PRIMARY KEY, domain TEXT NOT NULL, episode_id TEXT NOT NULL,
                split TEXT NOT NULL, arm TEXT NOT NULL, policy_digest TEXT NOT NULL,
                staged_digest TEXT, status TEXT NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS neural_decisions_v2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, domain TEXT NOT NULL,
                decision TEXT NOT NULL, result TEXT NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS neural_eval_use_v2 (
                item TEXT NOT NULL, purpose TEXT NOT NULL, decision_id INTEGER NOT NULL,
                PRIMARY KEY (item, purpose));
            CREATE TABLE IF NOT EXISTS neural_final_access_v2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, domain TEXT NOT NULL,
                events INTEGER NOT NULL, purpose TEXT NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            """)
        self._verify_experience()
        self._episodes = {}
        self._q = {}
        self._restore()

    # ================================================================ integrity
    def _verify_experience(self):
        """Every stored experience must hash to its recorded SHA (tamper check)."""
        for seq, body, digest in self.db.execute(
                "SELECT seq, body, sha256 FROM neural_experience_v2 ORDER BY seq"):
            if hashlib.sha256(body.encode()).hexdigest() != digest:
                self.journal.close()
                raise ValueError(f"altered neural experience at seq {seq}")

    def _record(self, kind, domain, group_key, split, payload):
        """Insert an experience once. Returns (sha, seq, newly_inserted)."""
        body = _canonical({"kind": kind, "domain": domain, "group_key": group_key,
                           "payload": payload})
        digest = hashlib.sha256(body.encode()).hexdigest()
        with self.db:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO neural_experience_v2(kind,domain,group_key,split,body,sha256)"
                " VALUES (?,?,?,?,?,?)", (kind, domain, group_key, split, body, digest))
        new = cur.rowcount == 1
        seq = self.db.execute("SELECT seq FROM neural_experience_v2 WHERE sha256=?",
                              (digest,)).fetchone()[0]
        return digest, seq, new

    def _credited(self, digest, lineage):
        return self.db.execute(
            "SELECT 1 FROM neural_credit_v2 WHERE experience_sha=? AND lineage=?",
            (digest, lineage)).fetchone() is not None

    def _credit(self, digest, lineage, kind, domain, before, after, updates):
        order = self.db.execute(
            "SELECT COALESCE(MAX(applied_order), 0) + 1 FROM neural_credit_v2 WHERE lineage=?",
            (lineage,)).fetchone()[0]
        with self.db:
            self.db.execute(
                "INSERT INTO neural_credit_v2(experience_sha,lineage,kind,domain,applied_order,"
                "digest_before,digest_after,updates_after) VALUES (?,?,?,?,?,?,?,?)",
                (digest, lineage, kind, domain, order, before, after, updates))

    def _payload(self, digest):
        row = self.db.execute("SELECT body FROM neural_experience_v2 WHERE sha256=?",
                              (digest,)).fetchone()
        return json.loads(row[0])["payload"]

    # ================================================================== restore
    def _restore(self):
        rows = self.journal.events(RECALL_OBJECTIVE)
        self._recall_ckpt = rows[-1] if rows else None
        self._recall_served = (LearnedRecall.from_state(unpack(rows[-1]["memory"]), seed=self.seed)
                               if rows else None)
        if self._recall_served is not None and self._recall_served.digest() != rows[-1]["weight_digest"]:
            raise ValueError("recall checkpoint weights do not match their recorded digest")
        self._recall_lineage = rows[-1]["weight_digest"] if rows else "genesis:recall"
        self._recall_working = self._rebuild_recall()
        for domain, actions in self.db.execute("SELECT domain, actions FROM neural_domains_v2").fetchall():
            self._q[domain] = self._load_q_slot(domain, tuple(json.loads(actions)))
        # An episode active at shutdown cannot be resumed: its pending choice
        # was lost, so resuming could duplicate or misattribute credit.
        with self.db:
            n = self.db.execute("UPDATE neural_episodes_v2 SET status='interrupted'"
                                " WHERE status='active'").rowcount
        if n:
            self.notes.append(f"{n} episode(s) interrupted by restart; not resumable")

    def _fresh_recall(self):
        return LearnedRecall(seed=self.seed, **self.recall_config)

    def _served_recall_copy(self):
        return (LearnedRecall.from_state(self._recall_served.to_state(), seed=self.seed)
                if self._recall_served else self._fresh_recall())

    def _rebuild_recall(self):
        base = self._served_recall_copy()
        credits = self.db.execute(
            "SELECT experience_sha, digest_after FROM neural_credit_v2 WHERE lineage=?"
            " ORDER BY applied_order", (self._recall_lineage,)).fetchall()
        for digest, _ in credits:
            base.train_pairs(LearnedRecall.pairs_from_feedback(self._payload(digest)), seed=digest)
        if credits and base.digest() != credits[-1][1]:
            self.notes.append("recall awake reconstruction digest mismatch; working reset to checkpoint")
            return self._served_recall_copy()
        return base

    def _load_q_slot(self, domain, actions):
        ckpts = [e for e in self.journal.events(Q_OBJECTIVE) if e["domain"] == domain]
        served_state = unpack(ckpts[-1]["memory"]) if ckpts else None
        slot = {"actions": actions, "served_state": served_state,
                "ckpt": ckpts[-1] if ckpts else None,
                "lineage": ckpts[-1]["weight_digest"] if ckpts else f"genesis:q:{domain}",
                "staged": None, "staged_state": None, "candidate": None}
        slot["served"] = self._new_q(actions, served_state)
        if ckpts and slot["served"].digest() != ckpts[-1]["weight_digest"]:
            raise ValueError(f"q[{domain}] checkpoint weights do not match their recorded digest")
        slot["working"] = self._new_q(actions, served_state)
        credits = self.db.execute(
            "SELECT experience_sha, digest_after FROM neural_credit_v2 WHERE lineage=? AND domain=?"
            " ORDER BY applied_order", (slot["lineage"], domain)).fetchall()
        for digest, _ in credits:
            p = self._payload(digest)
            slot["working"].observe(p["state"], p["action"], p["reward"], p["next_state"],
                                    p["done"], legal_next=p["legal_next"])
        if credits and slot["working"].digest() != credits[-1][1]:
            self.notes.append(f"q[{domain}] awake reconstruction mismatch; working reset")
            slot["working"] = self._new_q(actions, served_state)
        staged = [e for e in self.journal.events(Q_STAGED) if e["domain"] == domain]
        if staged:
            last = staged[-1]
            resolved = any(json.loads(r[0]).get("staged_digest") == last["weight_digest"]
                           for r in self.db.execute(
                               "SELECT result FROM neural_decisions_v2 WHERE kind='q' AND domain=?"
                               " AND decision IN ('promoted','rejected_not_better')", (domain,)))
            if not resolved:
                slot["staged"] = {"weight_digest": last["weight_digest"], "journal_tip": None}
                slot["staged_state"] = unpack(last["memory"])
                slot["candidate"] = self._new_q(actions, slot["staged_state"])
        return slot

    def _new_q(self, actions, state=None):
        if state is not None:
            q = NeuralQ.from_state(state, seed=self.seed)
            q.epsilon = self.q_config.get("epsilon", q.epsilon)
            return q
        return NeuralQ(actions, seed=self.seed, **self.q_config)

    # ============================================================= model states
    def _verified(self, kind, domain, digest):
        return any(e["kind"] == kind and e["domain"] == domain and e["weight_digest"] == digest
                   and e["passed"] for e in self.journal.events(VERIFY_OBJECTIVE))

    def model_state(self, kind, domain="recall"):
        if kind == "recall":
            served = self._recall_served.digest() if self._recall_served else None
            working = self._recall_working.digest()
            lineage = self._recall_lineage
        else:
            slot = self._q[domain]
            served = slot["ckpt"]["weight_digest"] if slot["ckpt"] else None
            working = slot["working"].digest()
            lineage = slot["lineage"]
        return {"served_digest": served, "working_digest": working,
                "served_state": None if served is None else
                ("verified" if self._verified(kind, domain, served) else "consolidated"),
                "working_state": "consolidated" if working == served else "provisional",
                "lineage": lineage}

    # ===================================================================== Q
    def _slot(self, domain, actions):
        slot = self._q.get(domain)
        if slot is None:
            if not actions:
                raise ValueError("first use of a domain must declare its actions")
            with self.db:
                self.db.execute("INSERT INTO neural_domains_v2(domain, actions) VALUES (?,?)",
                                (domain, json.dumps(list(actions))))
            slot = self._q[domain] = self._load_q_slot(domain, tuple(actions))
        elif actions and tuple(actions) != slot["actions"]:
            raise ValueError("domain action set mismatch")
        return slot

    @staticmethod
    def _episode_key(domain, episode_id):
        return _sha({"kind": "q", "domain": domain, "episode_id": episode_id})[:32]

    def choose(self, *, episode_id, domain, state, legal_actions=None, actions=None,
               explore=True):
        if not isinstance(domain, str) or not domain.strip():
            raise ValueError("nonempty domain required")
        if not isinstance(episode_id, str) or not episode_id.strip():
            raise ValueError("nonempty episode_id required")
        slot = self._slot(domain, actions)
        key = self._episode_key(domain, episode_id)
        ep = self._episodes.get(key)
        if ep is None:
            row = self.db.execute("SELECT status FROM neural_episodes_v2 WHERE episode_key=?",
                                  (key,)).fetchone()
            if row is not None:
                raise ValueError(f"episode_id already used ({row[0]}); start a new episode_id")
            if len(self._episodes) >= 256:
                raise ValueError("too many active episodes")
            split = split_for("q:" + key, Q_SPLITS)
            staged = slot["staged"]["weight_digest"] if slot["staged"] else None
            if split == "promotion":
                arm = "candidate" if staged and int(key[:2], 16) % 2 else "incumbent"
            else:
                arm = "working" if split == "train" else "served"
            policy = {"working": slot["working"], "candidate": slot["candidate"],
                      "incumbent": slot["served"], "served": slot["served"]}[arm]
            ep = {"key": key, "domain": domain, "split": split, "arm": arm, "policy": policy,
                  "pending": None, "t": 0}
            with self.db:
                self.db.execute(
                    "INSERT INTO neural_episodes_v2(episode_key,domain,episode_id,split,arm,"
                    "policy_digest,staged_digest,status) VALUES (?,?,?,?,?,?,?, 'active')",
                    (key, domain, episode_id, split, arm, policy.digest(), staged))
            self._episodes[key] = ep
        if ep["pending"] is not None:
            raise ValueError("feedback required before next choice")
        learner = ep["split"] == "train"
        action = ep["policy"].choose(state, legal=legal_actions, explore=explore and learner)
        ep["pending"] = (state, action)
        states = self.model_state("q", domain)
        policy_state = ("staged_candidate" if ep["arm"] == "candidate"
                        else states["working_state"] if ep["arm"] == "working"
                        else states["served_state"] or "untrained")
        return {"schema": SCHEMA, "episode_id": episode_id, "domain": domain,
                "action": slot["actions"][action], "action_index": action,
                "split": ep["split"], "arm": ep["arm"], "policy_state": policy_state,
                "q_values": [round(v, 6) for v in ep["policy"].values(state)],
                "ground_truth_verified": False}

    def feedback(self, *, episode_id, reward, next_state=None, done=False,
                 next_legal_actions=None, domain=None):
        matches = [e for e in self._episodes.values()
                   if e["key"] == self._episode_key(e["domain"], episode_id)
                   and (domain is None or e["domain"] == domain)]
        if len(matches) != 1 or matches[0]["pending"] is None:
            raise ValueError("no uncredited choice for episode")
        ep = matches[0]
        if type(done) is not bool:
            raise ValueError("done must be boolean")
        if type(reward) not in (int, float) or not math.isfinite(reward):
            raise ValueError("finite reward required")
        if not done and next_state is None:
            raise ValueError("nonterminal feedback needs next_state")
        state, action = ep["pending"]
        slot = self._q[ep["domain"]]
        legal_next = None
        if not done and next_legal_actions is not None:
            legal_next = slot["working"]._legal(next_legal_actions)
        payload = {"t": ep["t"], "state": state, "action": action, "reward": reward,
                   "next_state": None if done else next_state, "done": done,
                   "legal_next": legal_next, "arm": ep["arm"]}
        digest, seq, new = self._record("q", ep["domain"], ep["key"], ep["split"], payload)
        learned, out = False, {}
        if ep["split"] == "train" and not self._credited(digest, slot["lineage"]):
            q = slot["working"]
            before = q.digest()
            q.observe(state, action, reward, None if done else next_state, done,
                      legal_next=legal_next)
            after = q.digest()
            self._credit(digest, slot["lineage"], "q", ep["domain"], before, after, q.updates)
            learned, out = True, {"digest_before": before, "digest_after": after}
        ep["pending"] = None
        ep["t"] += 1
        if done:
            with self.db:
                self.db.execute("UPDATE neural_episodes_v2 SET status='done' WHERE episode_key=?",
                                (ep["key"],))
            del self._episodes[ep["key"]]
        return {"schema": SCHEMA, "recorded": new, "duplicate": not new,
                "experience_sha256": digest, "experience_seq": seq,
                "learned_online": learned, "split": ep["split"], "arm": ep["arm"],
                "gradient_updates": slot["working"].updates, **out,
                "reward_origin": "host_reported_unverified"}

    def _episode_returns(self, domain, keys):
        returns = {}
        for key, body in self.db.execute(
                "SELECT group_key, body FROM neural_experience_v2 WHERE kind='q' AND domain=?"
                " ORDER BY seq", (domain,)):
            if key in keys:
                returns[key] = returns.get(key, 0.0) + json.loads(body)["payload"]["reward"]
        return returns

    def _consolidate_q(self, domain, epochs, decision_seed):
        slot = self._q.get(domain)
        if slot is None:
            raise ValueError("unknown domain")
        if slot["staged"] is None:
            return self._stage_q(slot, domain, epochs, decision_seed)
        staged = slot["staged"]["weight_digest"]
        used = {r[0] for r in self.db.execute(
            "SELECT item FROM neural_eval_use_v2 WHERE purpose='q_ab'")}
        rows = self.db.execute(
            "SELECT episode_key, arm FROM neural_episodes_v2 WHERE domain=? AND split='promotion'"
            " AND status='done' AND staged_digest=?", (domain, staged)).fetchall()
        fresh = [(k, a) for k, a in rows if k not in used]
        rets = self._episode_returns(domain, {k for k, _ in fresh})
        cand = [rets[k] for k, a in fresh if a == "candidate" and k in rets]
        inc = [rets[k] for k, a in fresh if a == "incumbent" and k in rets]
        base = {"schema": SCHEMA, "kind": "q", "domain": domain, "staged_digest": staged,
                "metric": "live_cumulative_return_per_episode",
                "candidate_episodes": len(cand), "incumbent_episodes": len(inc),
                "required_per_arm": MIN_AB_EPISODES}
        if len(cand) < MIN_AB_EPISODES or len(inc) < MIN_AB_EPISODES:
            return {**base, "decision": "ab_in_progress", "promoted": False}
        mc, mi = sum(cand) / len(cand), sum(inc) / len(inc)
        lb = unpaired_lower_bound(cand, inc, seed=decision_seed)
        evidence = {"staged": staged, "episodes": sorted(fresh), "returns": rets}
        quality = score_memory(baseline=mi, candidate=mc, samples=len(cand) + len(inc),
                               evaluation_sha256=_sha(evidence))
        promote = mc > mi and lb > 0 and quality["promotable"]
        result = {**base, "incumbent_mean_return": mi, "candidate_mean_return": mc,
                  "lower_95_bound_of_gain": lb, "quality": quality,
                  "evaluation_sha256": _sha(evidence), "consumed_episodes": len(fresh),
                  "decision": "promoted" if promote else "rejected_not_better",
                  "promoted": promote}
        if promote:
            result.update(self._promote_q(slot, domain, result))
        slot["staged"], slot["staged_state"], slot["candidate"] = None, None, None
        result["_consume"] = [("q_ab", k) for k, _ in fresh]
        return result

    def _stage_q(self, slot, domain, epochs, decision_seed):
        train = [json.loads(body)["payload"] for body, in self.db.execute(
            "SELECT body FROM neural_experience_v2 WHERE kind='q' AND domain=? AND split='train'"
            " ORDER BY seq", (domain,))]
        candidate = NeuralQ.from_state(slot["working"].to_state(), seed=self.seed)
        items = [(candidate.encode(p["state"]), p["action"], float(p["reward"]),
                  None if p["done"] else candidate.encode(p["next_state"]), p["done"],
                  None if p["done"] else tuple(p["legal_next"] or range(len(slot["actions"]))))
                 for p in train]
        rng = random.Random(f"sleep-q:{decision_seed}")
        for _ in range(epochs):
            rng.shuffle(items)
            for i in range(0, len(items), candidate.batch):
                candidate.train_batch(items[i:i + candidate.batch])
        state = candidate.to_state()
        digest = candidate.digest()
        tip = self.journal.append({
            "objective": Q_STAGED, "iteration": len(self.journal.events(Q_STAGED)),
            "domain": domain, "weight_digest": digest, "parent_lineage": slot["lineage"],
            "parent_working_digest": slot["working"].digest(),
            "train_transitions": len(items), "epochs": epochs, "memory": pack(state)})
        slot["staged"] = {"weight_digest": digest, "journal_tip": tip}
        slot["staged_state"] = state
        slot["candidate"] = self._new_q(slot["actions"], state)
        return {"schema": SCHEMA, "kind": "q", "domain": domain,
                "decision": "staged_for_live_ab", "promoted": False, "staged_digest": digest,
                "train_transitions": len(items),
                "next": f"promotion-split episodes now alternate candidate/incumbent; "
                        f"call consolidate again after {MIN_AB_EPISODES} per arm"}

    def _promote_q(self, slot, domain, result):
        state, staged = slot["staged_state"], slot["staged"]
        memory = pack(state)
        tip = self.journal.append({
            "objective": Q_OBJECTIVE, "iteration": len(self.journal.events(Q_OBJECTIVE)),
            "domain": domain, "weight_digest": staged["weight_digest"],
            "parent_lineage": slot["lineage"], "staged_tip": staged.get("journal_tip"),
            "evaluation_sha256": result["evaluation_sha256"], "quality": result["quality"],
            "memory": memory})
        slot["served_state"] = state
        slot["served"] = self._new_q(slot["actions"], state)
        slot["working"] = self._new_q(slot["actions"], state)
        slot["ckpt"] = [e for e in self.journal.events(Q_OBJECTIVE) if e["domain"] == domain][-1]
        slot["lineage"] = staged["weight_digest"]
        return {"journal_tip": tip, "memory_mnemonic": memory["mnemonic"]}

    # ================================================================= recall
    def recall(self, *, query, candidates, limit=6, explore=0):
        """Serve the consolidated model (or lexical baseline); never the working one.

        ``explore`` adds the provisional working model's suggestions and
        seeded-random memories, labelled, so feedback can correct mistakes.
        """
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query required")
        if type(explore) is not int or not 0 <= explore <= 12:
            raise ValueError("explore must be 0..12")
        pairs = [(c["memory_id"], c["text"]) for c in candidates]
        if self._recall_served is None:
            ranked = sorted(({"memory_id": m, "score": lexical_score(query, t),
                              "lexical": lexical_score(query, t)} for m, t in pairs),
                            key=lambda r: (-r["score"], str(r["memory_id"])))[:limit]
            mode = "lexical_baseline_no_consolidated_model"
        else:
            ranked = self._recall_served.rank(query, pairs, limit=limit)
            mode = "learned_" + self.model_state("recall")["served_state"]
        out = {"schema": SCHEMA, "mode": mode, "results": ranked,
               "served_digest": self._recall_served.digest() if self._recall_served else None,
               "truth_verified": False}
        if explore:
            shown = {r["memory_id"] for r in ranked}
            own = [r for r in self._recall_working.rank(query, pairs)
                   if r["memory_id"] not in shown][:(explore + 1) // 2]
            taken = shown | {r["memory_id"] for r in own}
            rest = [p for p in pairs if p[0] not in taken]
            rng = random.Random(_sha({"q": query, "n": len(pairs)}))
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
        event = {"query": query,
                 "shown": [{"memory_id": c["memory_id"], "text": c["text"]} for c in shown],
                 "helpful": helpful}
        group = _sha(event)
        split = split_for("recall:" + group)
        digest, seq, new = self._record("recall", "recall", group, split, event)
        learned, out = False, {}
        if split == "train" and not self._credited(digest, self._recall_lineage):
            model = self._recall_working
            before = model.digest()
            model.train_pairs(LearnedRecall.pairs_from_feedback(event), seed=digest)
            after = model.digest()
            self._credit(digest, self._recall_lineage, "recall", "recall", before, after,
                         model.updates)
            learned, out = True, {"digest_before": before, "digest_after": after}
        return {"schema": SCHEMA, "recorded": new, "duplicate": not new, "split": split,
                "learned_online": learned, "experience_sha256": digest,
                "experience_seq": seq, "gradient_updates": self._recall_working.updates, **out}

    def _recall_events(self, split):
        return [(r[0], r[1], json.loads(r[2])["payload"]) for r in self.db.execute(
            "SELECT sha256, seq, body FROM neural_experience_v2 WHERE kind='recall' AND split=?"
            " ORDER BY seq", (split,))]

    def corpus(self):
        """Every memory BEAN has been shown outside the final split."""
        seen = {}
        for split in ("train", "dev", "promotion"):
            for _, _, e in self._recall_events(split):
                for c in e["shown"]:
                    seen.setdefault(str(c["memory_id"]), (c["memory_id"], c["text"]))
        return list(seen.values())

    def _consolidate_recall(self, epochs, decision_seed, replay="none"):
        train = self._recall_events("train")
        dev = [e for _, _, e in self._recall_events("dev")]
        used = {r[0] for r in self.db.execute(
            "SELECT item FROM neural_eval_use_v2 WHERE purpose='recall_promotion'")}
        fresh = [(sha, e) for sha, _, e in self._recall_events("promotion") if sha not in used]
        corpus = self.corpus()
        base = {"schema": SCHEMA, "kind": "recall", "domain": "recall",
                "metric": "promotion_split_hit_at_1_full_corpus", "corpus_size": len(corpus),
                "fresh_promotion_events": len(fresh), "required": MIN_PROMOTION,
                "train_events": len(train), "dev_events": len(dev)}
        if len(fresh) < MIN_PROMOTION:
            return {**base, "decision": "insufficient_fresh_promotion_evidence",
                    "promoted": False}
        candidate = LearnedRecall.from_state(
            self._recall_working.to_state(include_optimizer=True), seed=self.seed)
        # Default: no extra replay. Lab032 (5 seeds, + 3 with entity-disjoint dev)
        # found every replay strategy below awake-only learning on never-seen
        # people; sleep then verifies and checkpoints the awake model. Replay
        # strategies remain available explicitly and still face the same gate.
        fit = (candidate.fit([e for _, _, e in train], dev_events=dev, corpus=corpus,
                             max_epochs=epochs, seed=decision_seed, strategy=replay)
               if replay != "none" else {"strategy": "none", "epochs_run": 0})
        events = [e for _, e in fresh]
        if self._recall_served is None:
            inc = LearnedRecall.evaluate_full(lexical_score, events, corpus)
            incumbent = "lexical_baseline"
        else:
            inc = LearnedRecall.evaluate_full(self._recall_served.score, events, corpus)
            incumbent = "previous_consolidated_model"
        cand = LearnedRecall.evaluate_full(candidate.score, events, corpus)
        diffs = [c - i for c, i in zip(cand["per_event_hit"], inc["per_event_hit"])]
        lb = paired_lower_bound(diffs, seed=decision_seed)
        evidence = {"events": [s for s, _ in fresh], "incumbent": inc["per_event_hit"],
                    "candidate": cand["per_event_hit"],
                    "corpus": sorted(str(m) for m, _ in corpus)}
        quality = score_memory(baseline=100 * inc["hit_at_1"], candidate=100 * cand["hit_at_1"],
                               samples=len(events), evaluation_sha256=_sha(evidence))
        promote = cand["hit_at_1"] > inc["hit_at_1"] and lb > 0 and quality["promotable"]

        def strip(m):
            return {k: v for k, v in m.items() if k != "per_event_hit"}

        result = {**base, "incumbent": incumbent, "incumbent_eval": strip(inc),
                  "candidate_eval": strip(cand), "lower_95_bound_of_gain": lb,
                  "quality": quality, "evaluation_sha256": _sha(evidence), "fit": fit,
                  "decision": "promoted" if promote else "rejected_not_better",
                  "promoted": promote, "_consume": [("recall_promotion", s) for s, _ in fresh]}
        if promote:
            train_shas = [s for s, _, _ in train]
            digest = candidate.digest()
            memory = pack(candidate.to_state())
            tip = self.journal.append({
                "objective": RECALL_OBJECTIVE,
                "iteration": len(self.journal.events(RECALL_OBJECTIVE)),
                "domain": "recall", "weight_digest": digest,
                "parent_lineage": self._recall_lineage,
                "parent_working_digest": self._recall_working.digest(),
                "trained_through_seq": max((q for _, q, _ in train), default=0),
                "train_experience_sha256": _sha(train_shas), "train_events": len(train_shas),
                "evaluation_sha256": result["evaluation_sha256"], "quality": quality,
                "memory": memory})
            self._recall_served = LearnedRecall.from_state(candidate.to_state(), seed=self.seed)
            self._recall_ckpt = self.journal.events(RECALL_OBJECTIVE)[-1]
            self._recall_lineage = digest
            self._recall_working = self._served_recall_copy()
            result.update({"journal_tip": tip, "weight_digest": digest,
                           "memory_mnemonic": memory["mnemonic"]})
        # Rejected: the working model stays provisional; serving is unchanged.
        return result

    # ================================================================== sleep
    def consolidate(self, *, kind, domain=None, epochs=6, replay="none"):
        if type(epochs) is not int or not 1 <= epochs <= 50:
            raise ValueError("epochs must be 1..50")
        started = time.time()
        seed = self.db.execute("SELECT COUNT(*) FROM neural_decisions_v2").fetchone()[0]
        if kind == "q":
            result = self._consolidate_q(domain, epochs, seed)
        elif kind == "recall":
            result = self._consolidate_recall(epochs, seed, replay)
        else:
            raise ValueError("kind must be 'q' or 'recall'")
        consume = result.pop("_consume", [])
        result["seconds"] = round(time.time() - started, 3)
        with self.db:
            cur = self.db.execute(
                "INSERT INTO neural_decisions_v2(kind, domain, decision, result) VALUES (?,?,?,?)",
                (kind, domain or "recall", result["decision"], _canonical(result)))
            self.db.executemany(
                "INSERT OR IGNORE INTO neural_eval_use_v2(item, purpose, decision_id) VALUES (?,?,?)",
                [(item, purpose, cur.lastrowid) for purpose, item in consume])
        result["decision_id"] = cur.lastrowid
        return result

    # ======================================================= final evaluation
    def final_events(self, *, purpose, kind="recall", domain="recall"):
        """Untouched final-split events for an EXTERNAL evaluator. Every read is logged."""
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("state the purpose of reading the final split")
        events = [e for _, _, e in self._recall_events("final")] if kind == "recall" else []
        with self.db:
            self.db.execute("INSERT INTO neural_final_access_v2(kind,domain,events,purpose)"
                            " VALUES (?,?,?,?)", (kind, domain, len(events), purpose))
        return events

    def record_final_evaluation(self, *, kind, weight_digest, baseline, candidate, samples,
                                evaluator, evidence_sha256, domain="recall"):
        """An independent evaluator's verdict on exactly ``weight_digest``."""
        for v in (baseline, candidate):
            if type(v) not in (int, float) or not math.isfinite(v):
                raise ValueError("finite metrics required")
        if type(samples) is not int or samples < 1:
            raise ValueError("samples required")
        if not isinstance(evidence_sha256, str) or len(evidence_sha256) != 64:
            raise ValueError("evidence sha256 required")
        passed = samples >= MIN_PROMOTION and candidate > baseline
        tip = self.journal.append({
            "objective": VERIFY_OBJECTIVE, "iteration": len(self.journal.events(VERIFY_OBJECTIVE)),
            "kind": kind, "domain": domain, "weight_digest": weight_digest,
            "baseline": baseline, "candidate": candidate, "samples": samples,
            "evaluator": str(evaluator)[:200], "evidence_sha256": evidence_sha256,
            "passed": passed, "evaluator_independence": "caller_attested"})
        return {"schema": SCHEMA, "passed": passed, "journal_tip": tip,
                "model_state": self.model_state(kind, domain)}

    # ================================================================= lineage
    def lineage(self, kind="recall", domain="recall"):
        objective = RECALL_OBJECTIVE if kind == "recall" else Q_OBJECTIVE
        ckpts = [{k: v for k, v in e.items() if k != "memory"}
                 for e in self.journal.events(objective) if e.get("domain") == domain]
        lineage = self._recall_lineage if kind == "recall" else self._q[domain]["lineage"]
        credits = [dict(zip(("experience_sha", "applied_order", "digest_before", "digest_after",
                             "updates_after"), r)) for r in self.db.execute(
            "SELECT experience_sha, applied_order, digest_before, digest_after, updates_after"
            " FROM neural_credit_v2 WHERE lineage=? AND domain=? ORDER BY applied_order",
            (lineage, domain))]
        verifications = [e for e in self.journal.events(VERIFY_OBJECTIVE)
                         if e["kind"] == kind and e["domain"] == domain]
        return {"checkpoints": ckpts, "current_lineage": lineage,
                "awake_credits_in_current_lineage": credits, "verifications": verifications}

    def history(self, limit=20):
        rows = self.db.execute(
            "SELECT id, kind, domain, decision, result, recorded_at FROM neural_decisions_v2"
            " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [{"decision_id": r[0], "kind": r[1], "domain": r[2], "decision": r[3],
                 "result": json.loads(r[4]), "recorded_at": r[5]} for r in rows]

    def status(self):
        counts = {f"{r[0]}:{r[1]}": r[2] for r in self.db.execute(
            "SELECT kind, split, COUNT(*) FROM neural_experience_v2 GROUP BY kind, split")}
        return {"schema": SCHEMA, "engine": "stdlib_sparse_mlp",
                "recall": self.model_state("recall"),
                "q_domains": {d: {"actions": list(s["actions"]), **self.model_state("q", d),
                                  "staged_candidate": s["staged"]["weight_digest"] if s["staged"] else None,
                                  "working_gradient_updates": s["working"].updates}
                              for d, s in self._q.items()},
                "experience": counts,
                "final_split_reads": self.db.execute(
                    "SELECT COUNT(*) FROM neural_final_access_v2").fetchone()[0],
                "decisions": self.db.execute("SELECT COUNT(*) FROM neural_decisions_v2").fetchone()[0],
                "notes": list(self.notes),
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
    """Expose the service through BEAN's existing command inbox."""
    inbox.register("neural_choose", lambda msg, _: service.choose(**msg.args))
    inbox.register("neural_feedback", lambda msg, _: service.feedback(**msg.args))
    inbox.register("neural_recall", lambda msg, _: service.recall(**msg.args))
    inbox.register("neural_recall_feedback", lambda msg, _: service.recall_feedback(**msg.args))
    inbox.register("neural_consolidate", lambda msg, _: service.consolidate(**msg.args))
    inbox.register("neural_record_final_evaluation",
                   lambda msg, _: service.record_final_evaluation(**msg.args))
    inbox.register("neural_lineage", lambda msg, _: service.lineage(**msg.args))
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
