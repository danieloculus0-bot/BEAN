"""Learned recall: memory ranking that improves from usefulness feedback.

BEAN's existing ``recall_focused_claims`` ranks by transparent lexical match.
It cannot find a memory phrased with different words than the question
("vehicle" vs "car"), and it never gets better with use.

``LearnedRecall`` scores (query, memory) pairs with a small neural network over
query x memory word-interaction features. Each time the host reports which
retrieved memory actually helped, a pairwise (RankNet) update pushes the
helpful memory above the unhelpful ones. Associations learned from one query
transfer to new queries and new memories that share those words.

Honesty boundaries: the model learns *associations reported by feedback*.
It does not verify that a memory is true, and an unpromoted model must never
replace the lexical baseline (see ``bean.neural.service``).
"""
from __future__ import annotations

import hashlib
import json
import math
import random

from bean.neural.features import FeatureHasher, text_tokens
from bean.neural.nn import SparseMLP, logistic_grad

SCHEMA = "bean.neural.recall.v1"


def lexical_score(query, text):
    """Plain overlap score used as a feature and as an in-module fallback."""
    q, t = set(text_tokens(query, limit=16)), set(text_tokens(text, limit=64))
    return len(q & t) / max(1, len(q))


class LearnedRecall:
    def __init__(self, *, dim=1 << 15, hidden=(16,), lr=0.01, seed=0,
                 salt="bean-recall"):
        self.hasher = FeatureHasher(dim, salt=salt)
        self.net = SparseMLP(dim, 1, hidden=hidden, seed=seed, lr=lr,
                             activation="tanh", row_init="zero")
        self.rng = random.Random(f"bean-recall:{seed}")
        self.updates = 0
        self.pairs_seen = 0
        # Corpus statistics: how many distinct memories contain each word.
        # Lets the network learn that matching a RARE word (a name, a part
        # number) means more than matching a common one. Counts only.
        self.df = {}
        self.docs = set()

    def observe_corpus(self, texts):
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            if digest in self.docs:
                continue
            self.docs.add(digest)
            for tok in set(text_tokens(text, limit=64)):
                self.df[tok] = self.df.get(tok, 0) + 1

    def idf_overlap(self, query, text):
        q = text_tokens(query, limit=16)
        if not q:
            return 0.0
        t = set(text_tokens(text, limit=64))
        n = len(self.docs)

        def idf(tok):
            return math.log((n + 1) / (self.df.get(tok, 0) + 1)) + 1.0

        total = sum(idf(x) for x in q)
        return sum(idf(x) for x in q if x in t) / total

    def features(self, query, text):
        return self.hasher.encode_pair(query, text,
                                       extra={"idf_overlap": self.idf_overlap(query, text)})

    def score(self, query, text):
        return self.net.predict(self.features(query, text))[0]

    def rank(self, query, candidates, *, limit=None):
        """candidates: iterable of (memory_id, text). Returns ranked dicts.

        Inference never mutates the model: corpus statistics change only in
        training, so a model's outputs are a pure function of its lineage
        (required for exact restart reconstruction and weight digests).
        """
        candidates = list(candidates)
        scored = []
        for memory_id, text in candidates:
            scored.append({"memory_id": memory_id, "score": self.score(query, text),
                           "lexical": lexical_score(query, text)})
        scored.sort(key=lambda r: (-r["score"], -r["lexical"], str(r["memory_id"])))
        return scored[:limit] if limit else scored

    def digest(self):
        """SHA-256 of everything that determines this model's outputs."""
        state = self.to_state(include_optimizer=False)
        state.pop("updates"), state.pop("pairs_seen")
        return hashlib.sha256(json.dumps(state, sort_keys=True, separators=(",", ":"),
                                         allow_nan=False).encode()).hexdigest()

    def train_pairs(self, pairs, *, epochs=1, batch=16, seed=None):
        """pairs: list of (query, better_text, worse_text). RankNet loss.

        ``seed`` makes the shuffle a function of the experience (e.g. its SHA)
        instead of process history, so replaying the same experiences in the
        same order reproduces the same weights bit for bit.
        """
        pairs = list(pairs)
        rng = random.Random(seed) if seed is not None else self.rng
        self.observe_corpus(t for _, g, b in pairs for t in (g, b))
        total, n = 0.0, 0
        for _ in range(epochs):
            rng.shuffle(pairs)
            for start in range(0, len(pairs), batch):
                self.net.zero_grad()
                for query, good, bad in pairs[start:start + batch]:
                    sg, cg = self.net.forward(self.features(query, good), train=True)
                    sb, cb = self.net.forward(self.features(query, bad), train=True)
                    loss, d = logistic_grad(sg[0] - sb[0], 1)
                    self.net.backward(cg, [d])
                    self.net.backward(cb, [-d])
                    total += loss
                    n += 1
                # Two forward passes per pair: step uses the mean over both.
                self.net.step()
                self.updates += 1
        self.pairs_seen += n
        return total / n if n else None

    REPLAY_STRATEGIES = ("uniform", "prioritized", "failures", "uncertainty", "anchored")

    def _event_stats(self, event):
        """(RankNet loss, margin) of an event under the current model."""
        good = [c for c in event["shown"] if c["memory_id"] in event["helpful"]]
        bad = [c for c in event["shown"] if c["memory_id"] not in event["helpful"]]
        sg = [self.score(event["query"], c["text"]) for c in good]
        sb = [self.score(event["query"], c["text"]) for c in bad]
        losses = [logistic_grad(g - b, 1)[0] for g in sg for b in sb]
        return sum(losses) / max(1, len(losses)), min(sg) - max(sb)

    def replay_pairs(self, events, strategy, *, seed, contradictions=frozenset(),
                     usefulness=None):
        """One epoch of replay pairs chosen by ``strategy`` (deterministic by seed).

        uniform      every retained event once
        prioritized  sample events with probability ~ (loss + eps)^0.6
        failures     events the model currently gets wrong, and events whose
                     label contradicts another event, twice; plus 25% of the rest
        uncertainty  sample ~ exp(-margin) * (1 + log(1 + usefulness))
        anchored     uniform (the anchor itself is set by ``fit``)
        """
        rng = random.Random(f"replay:{strategy}:{seed}")
        events = list(events)
        if strategy in ("uniform", "anchored") or not events:
            chosen = events
        else:
            stats = [self._event_stats(e) for e in events]
            if strategy == "prioritized":
                weights = [(loss + 1e-3) ** 0.6 for loss, _ in stats]
                chosen = rng.choices(events, weights=weights, k=len(events))
            elif strategy == "failures":
                key = [hashlib.sha256(repr((e["query"], e["helpful"])).encode()).hexdigest()
                       for e in events]
                hard = [e for e, (_, m), k in zip(events, stats, key) if m <= 0 or k in contradictions]
                easy = [e for e, (_, m), k in zip(events, stats, key) if not (m <= 0 or k in contradictions)]
                chosen = hard + hard + rng.sample(easy, len(easy) // 4)
            elif strategy == "uncertainty":
                use = usefulness or {}
                weights = [math.exp(-max(-5.0, min(5.0, m))) *
                           (1 + math.log1p(sum(use.get(str(h), 0) for h in e["helpful"])))
                           for e, (_, m) in zip(events, stats)]
                chosen = rng.choices(events, weights=weights, k=len(events))
            else:
                raise ValueError("unknown replay strategy")
        return [x for e in chosen for x in self.pairs_from_feedback(e)]

    def fit(self, train_events, *, dev_events=None, corpus=None, max_epochs=6,
            patience=2, validation_fraction=0.15, seed=0, strategy="uniform", anchor=0.0):
        """Replay training with early stopping; epoch 0 (no replay) counts.

        Validation uses ``dev_events`` ranked against the full ``corpus`` when
        given (the service's development split: never the promotion or final
        split). Without them, a deterministic slice of the training events is
        held back and ranked within its shown lists (legacy behaviour).
        """
        events = list(train_events)
        if dev_events is None:
            events = sorted(events, key=lambda e: hashlib.sha256(
                repr((e["query"], e["helpful"])).encode()).hexdigest())
            n_val = max(1, int(len(events) * validation_fraction)) if len(events) >= 10 else 0
            val, fit_on = events[:n_val], events[n_val:]

            def measure():
                m = self.evaluate(self.score, val) if val else {"hit_at_1": 0.0, "mrr": 0.0}
                return (m["hit_at_1"], m["mrr"])
        else:
            val, fit_on = list(dev_events), events

            def measure():
                m = self.evaluate_full(self.score, val, corpus) if val else {"hit_at_1": 0.0, "mrr": 0.0}
                return (m["hit_at_1"], m["mrr"])
        if strategy not in self.REPLAY_STRATEGIES:
            raise ValueError("unknown replay strategy")
        if not fit_on:
            return {"epochs_run": 0, "best_epoch": 0, "validation_events": len(val)}
        # Contradictions: the same question labelled with different memories.
        by_q = {}
        for e in fit_on:
            by_q.setdefault(e["query"].casefold().strip(), set()).add(tuple(map(str, e["helpful"])))
        contradictions = {hashlib.sha256(repr((e["query"], e["helpful"])).encode()).hexdigest()
                          for e in fit_on if len(by_q[e["query"].casefold().strip()]) > 1}
        usefulness = {}
        for e in fit_on:
            for h in e["helpful"]:
                usefulness[str(h)] = usefulness.get(str(h), 0) + 1
        self.net.set_anchor(anchor if strategy == "anchored" else 0.0)
        pairs = []
        best, best_state, best_epoch, waited, history = measure(), self.to_state(
            include_optimizer=True), 0, 0, []
        for epoch in range(1, max_epochs + 1):
            pairs = self.replay_pairs(fit_on, strategy, seed=f"{seed}:{epoch}",
                                      contradictions=contradictions, usefulness=usefulness)
            loss = self.train_pairs(pairs, epochs=1, seed=f"fit:{seed}:{epoch}") if pairs else None
            score = measure()
            history.append({"epoch": epoch, "loss": loss,
                            "validation_hit_at_1": score[0], "validation_mrr": score[1]})
            if score > best:
                best, best_state, best_epoch, waited = score, self.to_state(
                    include_optimizer=True), epoch, 0
            else:
                waited += 1
                if waited >= patience:
                    break
        self.net.set_anchor(0.0)
        restored = LearnedRecall.from_state(best_state, seed=0)
        self.net, self.updates, self.pairs_seen = restored.net, restored.updates, restored.pairs_seen
        self.df, self.docs = restored.df, restored.docs
        return {"epochs_run": len(history), "best_epoch": best_epoch, "strategy": strategy,
                "contradicting_events": len(contradictions),
                "validation_events": len(val), "validation_scope":
                    "dev_split_full_corpus" if dev_events is not None else "train_slice_shown_lists",
                "train_pairs": len(pairs), "history": history}

    @staticmethod
    def evaluate_full(scorer, events, corpus):
        """Rank each event's helpful memory against the WHOLE corpus.

        ``corpus``: list of (memory_id, text). Unlike ``evaluate`` (which only
        reorders the memories that were shown), every other memory - hard
        negatives from other questions included - competes.
        """
        corpus = list(corpus)
        known = {str(m) for m, _ in corpus}
        hits, rr, per = 0, 0.0, []
        for event in events:
            pool = corpus + [(c["memory_id"], c["text"]) for c in event["shown"]
                             if str(c["memory_id"]) not in known]
            ranked = sorted(pool, key=lambda c: (-scorer(event["query"], c[1]), str(c[0])))
            helpful = {str(h) for h in event["helpful"]}
            hit, r = 0, 0.0
            for pos, (mid, _) in enumerate(ranked, 1):
                if str(mid) in helpful:
                    hit, r = int(pos == 1), 1.0 / pos
                    break
            hits += hit
            rr += r
            per.append(hit)
        n = max(1, len(events))
        return {"events": len(events), "hit_at_1": hits / n, "mrr": rr / n,
                "per_event_hit": per, "corpus_size": len(corpus), "scope": "full_corpus"}

    @staticmethod
    def pairs_from_feedback(event):
        """One feedback event -> (query, helpful, unhelpful) training pairs."""
        query = event["query"]
        good = [c["text"] for c in event["shown"] if c["memory_id"] in event["helpful"]]
        bad = [c["text"] for c in event["shown"] if c["memory_id"] not in event["helpful"]]
        return [(query, g, b) for g in good for b in bad]

    @staticmethod
    def evaluate(scorer, events):
        """Hit@1 and MRR of the first helpful memory, on recorded feedback."""
        hits, rr = 0, 0.0
        for event in events:
            ranked = sorted(event["shown"], key=lambda c: (
                -scorer(event["query"], c["text"]), str(c["memory_id"])))
            for pos, c in enumerate(ranked, 1):
                if c["memory_id"] in event["helpful"]:
                    hits += pos == 1
                    rr += 1.0 / pos
                    break
        n = max(1, len(events))
        return {"events": len(events), "hit_at_1": hits / n, "mrr": rr / n}

    def to_state(self, *, include_optimizer=False):
        # Checkpoints default to weights only: the sparse cross-feature layer
        # can be large and Adam moments are not needed to reproduce rankings.
        return {"schema": SCHEMA, "hasher": self.hasher.config(),
                "updates": self.updates, "pairs_seen": self.pairs_seen,
                "df": dict(sorted(self.df.items())), "docs": sorted(self.docs),
                "net": self.net.to_state(include_optimizer=include_optimizer)}

    @classmethod
    def from_state(cls, state, *, seed=0):
        if not isinstance(state, dict) or state.get("schema") != SCHEMA:
            raise ValueError("not a LearnedRecall state")
        net = SparseMLP.from_state(state["net"])
        model = cls(dim=state["hasher"]["dim"], hidden=net.hidden, lr=net.lr,
                    seed=seed, salt=state["hasher"]["salt"])
        model.net = net
        model.updates, model.pairs_seen = int(state["updates"]), int(state["pairs_seen"])
        model.df = {str(k): int(v) for k, v in state.get("df", {}).items()}
        model.docs = set(state.get("docs", []))
        return model


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)
