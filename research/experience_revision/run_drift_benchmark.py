"""Matched benchmark: does host-labelled experience change later native decisions?

Pre-registered before running (2026-12-04):
  Hypothesis: when the environment's hidden rule changes after BEAN learned a
  native symbolic rule, the candidate Core (falsification + revision from
  feedback) makes fewer wrong held-out answers than unchanged main, without
  answering fewer held-out questions correctly.
  Success: drift condition, pooled over seeds, candidate held-out WRONG count
  <= 50% of baseline AND candidate held-out CORRECT >= baseline.
  No-regression: stationary condition results identical to baseline per seed.
  Reported without a criterion: one corrupted host label (known cost).
  Failure of either criterion is retained as a negative result.

The oracle below is written independently of bean.learning.local_reasoner.
Everything is synthetic. Usage:
  python run_drift_benchmark.py --source <BEAN checkout> --arm <name> --out <file.jsonl>
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

LETTERS = "ABCDEFGHJKLMNPQRSTUVWYZ"   # no I/O/X lookalikes
TAG_RULES = ("digit_desc", "digit_asc", "letter_asc", "letter_desc")
GAUGE_RULES = ("median", "minimum", "maximum")


def oracle(grammar, items, rule):
    """Independent truth: items is a list of (letter, number)."""
    if grammar == "tags":
        key = {"digit_desc": lambda t: -t[1], "digit_asc": lambda t: t[1],
               "letter_asc": lambda t: t[0], "letter_desc": lambda t: [-ord(t[0])]}[rule]
        return "".join(t[0] for t in sorted(items, key=key))
    nums = sorted(items, key=lambda t: t[1])
    return {"minimum": nums[0][0], "maximum": nums[-1][0],
            "median": nums[len(nums) // 2][0]}[rule]


def make_item(rng, grammar):
    n = rng.choice((3, 5))
    letters = rng.sample(LETTERS, n)
    if grammar == "tags":
        nums = rng.sample(range(10), n)
        text = "ORCHID-7 tags " + " ".join(f"{a}{b}" for a, b in zip(letters, nums))
    else:
        nums = rng.sample(range(1, 100), n)
        text = "HARBOR-4 " + " ".join(f"{a}={b}" for a, b in zip(letters, nums))
    return text, list(zip(letters, nums))


def teaching_set(rng, grammar, rule):
    rules = TAG_RULES if grammar == "tags" else GAUGE_RULES
    while True:
        rows = [make_item(rng, grammar) for _ in range(3)]
        fits = [r for r in rules if all(oracle(grammar, it, r) == oracle(grammar, it, rule)
                                        for _, it in rows)]
        if fits == [rule] and len({q for q, _ in rows}) == 3:
            return [{"question": q, "answer": oracle(grammar, it, rule)} for q, it in rows]


def run_seed(Service, seed, grammar, condition):
    rng = random.Random(f"{seed}:{grammar}:{condition}")
    rules = TAG_RULES if grammar == "tags" else GAUGE_RULES
    taught = rng.choice(rules)
    world = rng.choice([r for r in rules if r != taught]) if condition == "drift" else taught
    corrupt_at = rng.randrange(12) if condition == "false_label" else None
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "bean.sqlite3"
        core = Service(db)
        learned = core.learn_local(domain="bench", task_ref="dev",
                                   examples=teaching_set(rng, grammar, taught),
                                   evidence_refs=["synthetic:teach"])
        stream = {"correct": 0, "wrong": 0, "abstain": 0, "revisions": 0}
        for i in range(12):
            q, items = make_item(rng, grammar)
            truth = oracle(grammar, items, world)
            out = core.reason_local(domain="bench", task_ref=f"s{i}", query=q)
            if out.get("status") != "locally_solved":
                stream["abstain"] += 1
                continue
            stream["correct" if out["answer"] == truth else "wrong"] += 1
            label = truth
            if i == corrupt_at:
                label = oracle(grammar, items, rng.choice([r for r in rules if
                               oracle(grammar, items, r) != truth] or [world]))
            fb = core.feedback(receipt_id=out["receipt_id"], expected=label,
                               evidence_refs=["synthetic:oracle"],
                               adjustment_hypothesis="host label differs")
            if (fb.get("rule_revision") or {}).get("status") == "revised_local_rule":
                stream["revisions"] += 1
        core.close()
        core = Service(db)                       # restart before held-out test
        hold = {"correct": 0, "wrong": 0, "abstain": 0}
        hrng = random.Random(f"holdout:{seed}:{grammar}")
        for i in range(40):
            q, items = make_item(hrng, grammar)
            out = core.reason_local(domain="bench", task_ref=f"h{i}", query=q)
            if out.get("status") != "locally_solved":
                hold["abstain"] += 1
            else:
                hold["correct" if out["answer"] == oracle(grammar, items, world) else "wrong"] += 1
        core.close()
    return {"seed": seed, "grammar": grammar, "condition": condition,
            "taught": taught, "world": world, "learned_op": learned.get("operation"),
            "stream": stream, "holdout": hold}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--refute-after", type=int, default=None,
                    help="pass refute_after to NativeReasoningService (sources that support it)")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.source).resolve()))
    from bean.learning.reasoning_service import NativeReasoningService
    if a.refute_after is not None:
        import functools
        NativeReasoningService = functools.partial(NativeReasoningService, refute_after=a.refute_after)
    with open(a.out, "w") as fh:
        for condition in ("drift", "stationary", "false_label"):
            for grammar in ("tags", "gauge"):
                for seed in range(a.seeds):
                    row = run_seed(NativeReasoningService, seed, grammar, condition)
                    row["arm"] = a.arm
                    fh.write(json.dumps(row, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
