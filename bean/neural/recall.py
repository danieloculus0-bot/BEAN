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
        """candidates: iterable of (memory_id, text). Returns ranked dicts."""
        candidates = list(candidates)
        self.observe_corpus(t for _, t in candidates)
        scored = []
        for memory_id, text in candidates:
            scored.append({"memory_id": memory_id, "score": self.score(query, text),
                           "lexical": lexical_score(query, text)})
        scored.sort(key=lambda r: (-r["score"], -r["lexical"], str(r["memory_id"])))
        return scored[:limit] if limit else scored

    def train_pairs(self, pairs, *, epochs=1, batch=16):
        """pairs: list of (query, better_text, worse_text). RankNet loss."""
        pairs = list(pairs)
        self.observe_corpus(t for _, g, b in pairs for t in (g, b))
        total, n = 0.0, 0
        for _ in range(epochs):
            self.rng.shuffle(pairs)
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

    def fit(self, train_events, *, max_epochs=6, patience=2, validation_fraction=0.15):
        """Replay training with early stopping.

        A deterministic slice of the TRAINING events (never the promotion
        holdout) is held back for validation; the epoch with the best
        validation hit@1/MRR is kept. Without this, repeated replay drives
        the network toward saturation and held-out accuracy falls.
        Returns a training report.
        """
        events = sorted(train_events, key=lambda e: hashlib.sha256(
            repr((e["query"], e["helpful"])).encode()).hexdigest())
        n_val = max(1, int(len(events) * validation_fraction)) if len(events) >= 10 else 0
        val, fit_on = events[:n_val], events[n_val:]
        pairs = [x for e in fit_on for x in self.pairs_from_feedback(e)]
        if not pairs:
            return {"epochs_run": 0, "best_epoch": 0, "validation_events": n_val}

        def measure():
            m = self.evaluate(self.score, val) if val else {"hit_at_1": 0.0, "mrr": 0.0}
            return (m["hit_at_1"], m["mrr"])

        best, best_state, best_epoch, waited, history = measure(), self.to_state(
            include_optimizer=True), 0, 0, []
        for epoch in range(1, max_epochs + 1):
            loss = self.train_pairs(pairs, epochs=1)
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
        restored = LearnedRecall.from_state(best_state, seed=0)
        self.net, self.updates, self.pairs_seen = restored.net, restored.updates, restored.pairs_seen
        return {"epochs_run": len(history), "best_epoch": best_epoch,
                "validation_events": n_val, "train_pairs": len(pairs), "history": history}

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
