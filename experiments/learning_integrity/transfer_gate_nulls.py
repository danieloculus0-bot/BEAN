"""Lab034: does the universal transfer gate certify noise? Legacy vs strict audit.

Background: #593's state-discovery lab found the legacy ``ExperienceCycle.transfer``
audit accepted policies fitted to coin-flip outcomes (null seeds 7 and 59).
This lab measures the false-certification rate and the power of the legacy
(mean-only, four controls) and strict (adds every constant action and a paired
one-sided 95% lower bound) audits on IDENTICAL learned policies.

Per seed: SpongeTD learns "estimate-trust" on 160 curve-length tasks, then the
same lesson is offered to five target families (12 probes + 40 held-out tasks):
* ``math``              real transfer (integrals; expected accept)
* ``periodic``          aliasing negative control (expected refuse)
* ``null_action_free``  math tasks, correctness a coin flip independent of action
* ``null_per_action``   math tasks, correctness a coin flip per (task, action)
* ``null_inverted``     math tasks, correctness of coarse and fine swapped

Everything runs on BEAN's own estimation tools; no external checkout needed.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

from bean.evaluation import universal_transfer_lab as lab
from bean.learning.experience_cycle import ExperienceCycle
from bean.memory.store import get_store, init_store
from bean.runtime.ecosystem_tools import ToolRegistry
from bean.runtime.estimation_tools import register_estimation_tools

SCHEMA = "bean.lab034.transfer_gate_nulls.v1"


class Null:
    """Wrap a task; replace its verdict with a seeded coin flip (or inversion)."""

    def __init__(self, task, mode, seed):
        self.t, self.mode, self.seed = task, mode, seed
        self.task_id, self.domain, self.family = task.task_id, task.domain, f"null_{mode}"
        self._last = None

    def observe(self, registry):
        return self.t.observe(registry)

    def act(self, registry, action):
        self._last = action
        return self.t.act(registry, action)

    def verify(self, answer):
        real = self.t.verify(answer)
        if self.mode == "inverted":
            correct = not real["correct"]
        elif self.mode == "action_free":
            correct = random.Random(f"{self.seed}:{self.task_id}").random() < 0.5
        else:
            correct = random.Random(f"{self.seed}:{self.task_id}:{self._last}").random() < 0.5
        return {**real, "correct": correct, "verified_by": f"null:{self.mode}"}


def run_seed(seed, work):
    init_store(str(work / "bean.sqlite"))
    registry = ToolRegistry()
    register_estimation_tools(registry)
    cycle = ExperienceCycle(space=lab.SPACE, actions=lab.ACTIONS, policy_path=str(work / "p.sqlite"),
                            bank_path=str(work / "b.sqlite"), registry=registry, safe_action="fine")
    try:
        cycle.snapshot("before_lesson")
        for t in lab.spatial_tasks(seed, 160):
            cycle.run(t, learn=True)
        families = {
            "math": lab.math_tasks(seed, 52),
            "periodic": lab.periodic_tasks(seed, 52),
            "null_action_free": [Null(t, "action_free", seed) for t in lab.math_tasks(seed + 500, 52)],
            "null_per_action": [Null(t, "per_action", seed) for t in lab.math_tasks(seed + 600, 52)],
            "null_inverted": [Null(t, "inverted", seed) for t in lab.math_tasks(seed + 700, 52)],
        }
        out = {}
        for name, tasks in families.items():
            row = {}
            for mode, strict in (("legacy", False), ("strict", True)):
                cycle.strict_audit = strict
                r = cycle.transfer(f"{name}#{mode}", probes=tasks[:12], holdouts=tasks[12:],
                                   frozen_snapshot="before_lesson")
                row[mode] = {"decision": r["decision"], "reason": r["reason"],
                             "probe_advantage": r["probe_advantage"],
                             "holdout_means": r["holdout_means"],
                             "lower_95": r.get("holdout_lower_95_bounds")}
            out[name] = row
        return out
    finally:
        cycle.close()
        get_store().close()


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", type=int, default=20)
    p.add_argument("--output", default="experiments/learning_integrity/evidence/lab034_transfer_gate_nulls.json")
    a = p.parse_args(argv)
    results = {}
    for seed in range(1, a.seeds + 1):
        with tempfile.TemporaryDirectory() as tmp:
            results[seed] = run_seed(seed, Path(tmp))
        print(seed, {f: (v["legacy"]["decision"], v["strict"]["decision"]) for f, v in results[seed].items()},
              flush=True)
    summary = {}
    for fam in results[1]:
        summary[fam] = {mode: {d: sum(1 for r in results.values() if r[fam][mode]["decision"] == d)
                               for d in ("accepted", "accepted_constant", "rejected", "inconclusive")}
                        for mode in ("legacy", "strict")}
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps({"schema": SCHEMA, "seeds": a.seeds, "summary": summary,
                                          "per_seed": results}, indent=1, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    sys.exit(main())
