"""Experience-driven state refinement: candidate state features from BEAN's own tool receipts.

When a lesson cannot separate cases that need different actions (its transfer is refused or
inconclusive), a person used to add a state bit by hand. This module lets BEAN propose the
candidates itself and keep one only if experience certifies it:

1. ``receipt_features`` flattens any JSON tool receipt into ``path=value`` counts (bucketed 0/1/2+).
   It knows nothing about the domain: only booleans, nulls and short categorical strings become
   features; hashes, long text and numbers are ignored.
2. ``candidate_pool`` keeps features that vary across the training receipts and have enough
   support, so unique values (part numbers, free text) drop out.
3. ``search`` gives each candidate (plus "no refinement") its own lesson space, trains every one
   on the *same* episodes, and scores them on a selection set. Ties prefer the simpler state.
4. Only the winner is certified, on fresh tasks, through the existing transfer gate
   (``ExperienceCycle.transfer``: probes, then held-out audit against frozen, no-memory, random and
   safe-default controls), plus two more conditions: its paired per-task advantage over the best
   *constant* action for the family, on the same held-out tasks, must have a one-sided 95% lower
   bound above zero (otherwise it may only have learned a family-wide default, or noise), and it
   must not do worse on the source family.

Candidates are drawn from the target family's receipts only: a refinement has to vary within the
family where the lesson fails. (A first run that pooled source and target receipts dropped the right
feature below the support threshold, and a shuffled-outcome null "certified" a feature that merely
identified the family; both are recorded in docs/STATE_DISCOVERY_LAB.md.)

Selection and certification use disjoint tasks, so choosing from many candidates cannot by itself
produce a certified result. What stays human-designed: the bucketing rule, the support threshold
and which receipts a task exposes.
"""
from __future__ import annotations

import re
from typing import Callable

HEX = re.compile(r"^[0-9a-f]{16,}$")
MAX_STRING = 32


def _leaf_key(path: str, value) -> str | None:
    if isinstance(value, bool) or value is None:
        return f"{path}={value}"
    if isinstance(value, str):
        v = value.strip()
        if not v or len(v) > MAX_STRING or HEX.match(v) or len(v.split()) > 4:
            return None
        return f"{path}={v}"
    return None   # numbers are not categorical evidence here


def receipt_features(receipt, path: str = "") -> dict[str, int]:
    """``{path=value: count}`` over every categorical leaf; list elements share the path ``name[]``."""
    out: dict[str, int] = {}

    def walk(node, p):
        if isinstance(node, dict):
            for k in sorted(node):
                walk(node[k], f"{p}.{k}" if p else str(k))
        elif isinstance(node, list):
            out[f"{p}[]#nonempty"] = out.get(f"{p}[]#nonempty", 0) + (1 if node else 0)
            for item in node:
                walk(item, f"{p}[]")
        else:
            key = _leaf_key(p, node)
            if key:
                out[key] = out.get(key, 0) + 1

    walk(receipt, path)
    return out


def bucket(count: int) -> int:
    return 0 if count <= 0 else 1 if count == 1 else 2


def candidate_pool(feature_sets: list[dict], *, min_support: float = 0.1) -> list[str]:
    """Features that take more than one bucketed value across receipts, with enough support."""
    n = len(feature_sets)
    keys = sorted({k for fs in feature_sets for k in fs})
    pool, seen = [], set()
    for k in keys:
        values = tuple(bucket(fs.get(k, 0)) for fs in feature_sets)
        present = sum(1 for v in values if v)
        if len(set(values)) > 1 and present >= min_support * n and n - present >= min_support * n:
            # Features that split the receipts the same way (or exactly oppositely) are one candidate.
            labels = {}
            signature = tuple(labels.setdefault(v, len(labels)) for v in values)
            flipped = tuple(1 - x for x in signature) if set(signature) == {0, 1} else signature
            if signature in seen or flipped in seen:
                continue
            seen.add(signature)
            pool.append(k)
    return pool


class RefinedTask:
    """A task seen through ``base state + [bucket(feature)]``; observation is computed once and reused."""

    def __init__(self, base, feature: str | None):
        self.base, self.feature = base, feature
        self.domain, self.family, self.task_id = base.domain, base.family, base.task_id
        self.reference = getattr(base, "reference", "")

    def _observe_base(self, registry):
        if not hasattr(self.base, "_cached_observation"):
            self.base._cached_observation = self.base.observe(registry)
            self.base._cached_features = receipt_features(self.base.receipts())
        return self.base._cached_observation

    def features(self, registry) -> dict:
        self._observe_base(registry)
        return self.base._cached_features

    def observe(self, registry):
        obs = self._observe_base(registry)
        extra = [bucket(self.base._cached_features.get(self.feature, 0))] if self.feature else []
        return {**obs, "state": list(obs["state"]) + extra}

    def act(self, registry, action):
        return self.base.act(registry, action)

    def verify(self, answer):
        return self.base.verify(answer)

    def unavailable(self, registry):
        return self.base.unavailable(registry) if hasattr(self.base, "unavailable") else set()


def _score(cycle, tasks) -> float:
    rows = [cycle.run(t, learn=False, record=False, honor_transfer=False) for t in tasks]
    return sum(r["reward"] for r in rows) / len(rows)


def search(make_cycle: Callable[[str], object], registry, *, family: str, train: list, selection: list,
           certify_probes: list, certify_holdouts: list, source_holdout: list,
           min_support: float = 0.1, max_candidates: int = 60) -> dict:
    """Find, by experience, the one receipt feature (if any) that the lesson needs for ``family``.

    ``train`` and ``selection`` may mix source and target tasks; certification tasks must be fresh.
    ``make_cycle(space_suffix)`` returns a new ExperienceCycle whose space is unique to the suffix.
    """
    # Candidates must vary *within* the family where the lesson fails; a feature that only tells
    # families apart would let a policy learn a family-wide constant, which is not a distinction.
    in_family = [t for t in train if t.family == family] or train
    feats = [RefinedTask(t, None).features(registry) for t in in_family]
    pool = candidate_pool(feats, min_support=min_support)[:max_candidates]
    scores, cycles = [], {}
    for feature in [None, *pool]:
        cycle = make_cycle(feature or "base")
        cycle.snapshot("before_lesson")
        for t in train:
            cycle.run(RefinedTask(t, feature), learn=True)
        s = _score(cycle, [RefinedTask(t, feature) for t in selection])
        scores.append({"feature": feature, "selection_mean_reward": round(s, 4)})
        cycles[feature] = cycle
    best = max(scores, key=lambda r: (r["selection_mean_reward"], r["feature"] is None))
    chosen = best["feature"]
    tied = [r["feature"] for r in scores if r["selection_mean_reward"] == best["selection_mean_reward"]]
    cycle = cycles[chosen]
    cert = cycle.transfer(family, probes=[RefinedTask(t, chosen) for t in certify_probes],
                          holdouts=[RefinedTask(t, chosen) for t in certify_holdouts], frozen_snapshot="before_lesson")
    base_source = _score(cycles[None], [RefinedTask(t, None) for t in source_holdout])
    chosen_source = _score(cycle, [RefinedTask(t, chosen) for t in source_holdout])
    held = [RefinedTask(t, chosen) for t in certify_holdouts]
    constants = _constant_means(cycle, registry, held)
    refined_holdout = (cert["audit"] or {}).get("means", {}).get("experienced")
    margin = _paired_margin(cycle, registry, held, max(constants, key=constants.get))
    beats_constant = refined_holdout is not None and margin["lower_95"] > 0
    for c in cycles.values():
        c.close()
    return {"schema": "bean.state_refinement.v1", "family": family, "pool_size": len(pool), "chosen": chosen,
            "tied_with": [f for f in tied if f != chosen], "scores": sorted(scores, key=lambda r: -r["selection_mean_reward"]),
            "certification": {k: cert[k] for k in ("decision", "reason", "holdout_means", "probe_advantage")},
            "best_constant_action": {"means": constants, "refined": refined_holdout, "paired": margin,
                                     "beaten": beats_constant},
            "source_no_forgetting": {"base": round(base_source, 4), "refined": round(chosen_source, 4),
                                     "held": chosen_source >= base_source},
            "certified": (cert["decision"] == "accepted" and chosen is not None and chosen_source >= base_source
                          and beats_constant)}


def _paired_margin(cycle, registry, tasks, constant: str) -> dict:
    """Per-task advantage of the refined policy over always taking ``constant``, with a one-sided 95%
    lower bound (normal approximation; at least 30 tasks required). Pre-registered after a
    shuffled-outcome null passed a mean-only comparison by 0.375 (see docs/STATE_DISCOVERY_LAB.md)."""
    import math
    import statistics
    if len(tasks) < 30:
        raise ValueError("at least 30 held-out tasks are required for the paired bound")
    diffs = []
    for t in tasks:
        refined = cycle.run(t, learn=False, record=False, honor_transfer=False)["reward"]
        obs = t.observe(registry)
        res = t.act(registry, constant)
        diffs.append(refined - cycle.rewards.score(t.verify(res["answer"])["correct"], obs["cost"] + res["cost"]))
    mean, sd = statistics.fmean(diffs), statistics.stdev(diffs)
    lower = mean - 1.6449 * sd / math.sqrt(len(diffs))
    return {"constant": constant, "mean_advantage": round(mean, 4), "lower_95": round(lower, 4), "n": len(diffs)}


def _constant_means(cycle, registry, tasks) -> dict:
    """Mean reward of always taking each single action on these tasks (the family-constant control)."""
    out = {}
    for action in cycle.actions:
        total = 0.0
        for t in tasks:
            obs = t.observe(registry)
            res = t.act(registry, action)
            total += cycle.rewards.score(t.verify(res["answer"])["correct"], obs["cost"] + res["cost"])
        out[action] = round(total / len(tasks), 4)
    return out
