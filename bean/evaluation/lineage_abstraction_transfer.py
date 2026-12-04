"""Does retained lineage experience help BEAN when fresh feedback is scarce?

Matched, held-out synthetic experiment over BEAN's actual Core revision path
(``NativeReasoningService.revise_discovered_analogy``) and its SHA-journaled
SQLite reasoning memory. No network, model or device calls.

Each trial builds a revision lineage of ``K`` earlier worlds learned at the
standard 12-probe budget, then meets a NEW held-out world with only ``b``
probes. Arms (identical observations, reward budget and validation pool):

* ``cold``             - active disagreement search, no retained experience
* ``passive``          - random probes, no retained experience
* ``revise_concrete``  - existing Core revision: parent's exact rule steers probes
* ``revise_lineage``   - Core revision that first measures which abstraction of
                         its own past rules persisted, and carries only that

Conditions (the learner is never told which one it is in):

* ``structure_persists`` - same rule form, new channels/polarity each world
* ``stationary``         - the identical rule recurs (concrete reuse should win)
* ``structure_changes``  - lineage from one form, test world of another form
* ``single_ancestor``    - one earlier world: too little history to measure

Blind scores use 48 withheld cases evaluated only by the World fixture after
learning. This is bounded numeric program search, not open-domain reasoning,
cross-domain transfer, AGI or evidence about consciousness.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import tempfile

from bean.evaluation.active_abstraction_benchmark import World
from bean.learning.active_hypothesis import act, discover
from bean.learning.reasoning_service import NativeReasoningService

SCHEMA = "bean.evaluation.lineage_abstraction_transfer.v1"
FAMILIES = ("channel", "difference", "parity")
CONDITIONS = ("structure_persists", "stationary", "structure_changes",
              "single_ancestor")
ARMS = ("cold", "passive", "revise_concrete", "revise_lineage")
BUDGETS = (2, 3, 4, 6, 8, 12)
BLIND = tuple(str(50000 + i) for i in range(48))
LINEAGE_LENGTH = 4
LINEAGE_BUDGET = 12
# Disjoint world-ID ranges. The development block was inspected while the
# method was designed; the confirmation block was frozen before it was run.
BLOCKS = {
    "development": {"lineage_base": 700000, "test_base": 900000},
    "confirmation": {"lineage_base": 3000000, "test_base": 5000000},
    # Added with preregistered Amendment A after v1 failed H3; never run
    # before that amendment was committed.
    "replication": {"lineage_base": 7000000, "test_base": 9000000},
}


def _ids(generation, count, offset):
    return tuple(str(generation * 1000000 + offset + i) for i in range(count))


def _blind(rule, world):
    if rule is None:
        return 0, len(BLIND)
    return sum(act(rule, world.observe(case)) == world.correct_action(case)
               for case in BLIND), 0


def _sign_test(wins, losses):
    """Exact two-sided binomial sign test, ties excluded."""
    n = wins + losses
    if n == 0:
        return None
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _worlds(block, condition, family_index, seed, budget):
    base = BLOCKS[block]
    test_family = FAMILIES[family_index]
    lineage_family = (FAMILIES[(family_index + 1) % len(FAMILIES)]
                      if condition == "structure_changes" else test_family)
    length = 1 if condition == "single_ancestor" else LINEAGE_LENGTH
    stem = (CONDITIONS.index(condition) * 100000 + seed * 100
            + family_index * 10)
    if condition == "stationary":
        fixed = base["lineage_base"] + stem
        lineage = [World(fixed, lineage_family) for _ in range(length)]
        test = World(fixed, test_family)
    else:
        lineage = [World(base["lineage_base"] + stem + g * 1000, lineage_family)
                   for g in range(1, length + 1)]
        test = World(base["test_base"] + stem + budget, test_family)
    return lineage, test


def run_trial(block, condition, family_index, seed, budget, workdir):
    lineage, test = _worlds(block, condition, family_index, seed, budget)
    db = Path(workdir) / f"{condition}-{family_index}-{seed}-{budget}.sqlite3"
    service = NativeReasoningService(db, model=None)
    try:
        parent = None
        lineage_status = []
        for generation, world in enumerate(lineage, 1):
            arguments = dict(
                domain="synthetic_numeric_control",
                task_ref=f"lineage-{generation}",
                source_ref=f"bean-benchmark:World:{world.world_id}",
                probe_ids=_ids(generation, 40, 100),
                validation_probe_ids=_ids(generation, 8, 1000),
                observe=world.observe, reward=world.feedback,
                budget=LINEAGE_BUDGET, seed=world.world_id,
                include_products=True)
            if parent is None:
                result = service.discover_analogy(**arguments)
            else:
                result = service.revise_discovered_analogy(
                    parent_receipt_id=parent, prior_mode="concrete",
                    **arguments)
            parent = result["receipt_id"]
            lineage_status.append(result["status"])
        generation = len(lineage) + 1
        common = dict(probe_ids=_ids(generation, 40, 100),
                      validation_probe_ids=_ids(generation, 8, 1000),
                      observe=test.observe, reward=test.feedback,
                      budget=budget, seed=test.world_id, include_products=True)
        reports = {
            "cold": discover(method="disagreement", **common),
            "passive": discover(method="passive", **common),
        }
        for arm, mode in (("revise_concrete", "concrete"),
                          ("revise_lineage", "lineage")):
            reports[arm] = service.revise_discovered_analogy(
                parent_receipt_id=parent, domain="synthetic_numeric_control",
                task_ref=f"heldout-{arm}", source_ref=f"World:{test.world_id}",
                prior_mode=mode, **common)
    finally:
        service.close()
    calls = {arm: reports[arm]["reward_calls"] for arm in ARMS}
    if len(set(calls.values())) != 1:
        raise RuntimeError(f"Unequal feedback budgets: {calls}")
    arms = {}
    for arm in ARMS:
        correct, abstained = _blind(reports[arm]["selected_rule"], test)
        arms[arm] = {"correct": correct, "abstained": abstained}
    abstraction = reports["revise_lineage"].get("lineage_abstraction", {})
    return {
        "block": block, "condition": condition,
        "family": FAMILIES[family_index], "seed": seed, "budget": budget,
        "test_world": test.world_id,
        "lineage_worlds": [w.world_id for w in lineage],
        "lineage_status": lineage_status,
        "reward_calls_per_arm": calls["cold"],
        "lineage_level": abstraction.get("level"),
        "lineage_applied": abstraction.get("applied"),
        "arms": arms,
    }


def summarize(rows):
    summary = {}
    for condition in CONDITIONS:
        for budget in BUDGETS:
            part = [r for r in rows
                    if r["condition"] == condition and r["budget"] == budget]
            if not part:
                continue
            cell = {"worlds": len(part), "blind_cases": len(part) * len(BLIND)}
            for arm in ARMS:
                cell[arm] = sum(r["arms"][arm]["correct"] for r in part)
                cell[arm + "_abstained"] = sum(
                    r["arms"][arm]["abstained"] for r in part)
            for other in ("revise_concrete", "cold"):
                wins = sum(r["arms"]["revise_lineage"]["correct"] >
                           r["arms"][other]["correct"] for r in part)
                losses = sum(r["arms"]["revise_lineage"]["correct"] <
                             r["arms"][other]["correct"] for r in part)
                cell[f"lineage_vs_{other}"] = {
                    "wins": wins, "losses": losses,
                    "ties": len(part) - wins - losses,
                    "sign_test_p": _sign_test(wins, losses)}
            levels = {}
            for r in part:
                key = str(r["lineage_level"])
                levels[key] = levels.get(key, 0) + 1
            cell["lineage_levels_measured"] = levels
            summary[f"{condition}_b{budget}"] = cell
    return summary


def run(block="confirmation", seeds=30, budgets=BUDGETS):
    if block not in BLOCKS:
        raise ValueError("Unknown seed block")
    if not 2 <= seeds <= 200:
        raise ValueError("seeds must be 2..200")
    rows = []
    with tempfile.TemporaryDirectory() as workdir:
        for condition in CONDITIONS:
            for family_index in range(len(FAMILIES)):
                for seed in range(seeds):
                    for budget in budgets:
                        rows.append(run_trial(block, condition, family_index,
                                              seed, budget, workdir))
    report = {
        "schema": SCHEMA, "block": block, "seeds_per_family": seeds,
        "families": list(FAMILIES), "conditions": list(CONDITIONS),
        "arms": list(ARMS), "budgets": list(budgets),
        "blind_cases_per_world": len(BLIND),
        "lineage_length": LINEAGE_LENGTH, "lineage_budget": LINEAGE_BUDGET,
        "equal_reward_calls_verified": True,
        "family_label_given_to_learner": False,
        "blind_cases_used_for_learning": False,
        "independently_audited": False,
        "scope": "synthetic_numeric_control_not_general_intelligence",
        "summary": summarize(rows),
        "individual_trials": rows,
    }
    report["report_sha256"] = sha256(json.dumps(
        report, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--block", choices=sorted(BLOCKS), default="confirmation")
    parser.add_argument("--seeds", type=int, default=30)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.block, args.seeds)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for key, cell in report["summary"].items():
        print(key, {arm: cell[arm] for arm in ARMS},
              "of", cell["blind_cases"], cell["lineage_levels_measured"])
    print("report_sha256", report["report_sha256"])


if __name__ == "__main__":
    main()
