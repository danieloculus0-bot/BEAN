"""Lab035: longitudinal growth across six restarted sessions with changing conditions.

One persistent BEAN (MethodSelector + SpongeTD lesson + NeuralQ lesson, all on
disk) lives through six sessions. Every session starts from disk (restart).

  S1  spatial, math                         acquisition
  S2  + cad-plate (EZ-CAD)                  new tool, new domain
  S3  + fea (EZ-FEA)                        new tool, new domain
  S4  EZ-CAD unavailable                    adaptation to a lost tool
  S5  EZ-CAD back; 40% of cad parts carry   correction of a previously learned trust
      undeclared holes ("cad-drift")
  S6  + periodic, + impossible tolerance    recognising insufficient knowledge

Before practising a new family BEAN is tested on it cold (zero-shot transfer).
After each session every family seen so far is tested on fresh held-out tasks
(retention). BEAN chooses its own practice allocation from its own scoreboard:
families where its own recorded reward is lowest and its posterior uncertainty
highest get more practice ("curriculum_from_scoreboard"); the allocation and
its inputs are recorded every session. Oracle and best-fixed-method rewards are
computed for the report only; BEAN never sees them.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from method_selection_lab import (ASK, CORRECT, FIXED, WRONG, Executor, Tight, cad_tasks,  # noqa: E402
                                  features, lab, method_costs, open_all)
from bean.memory.store import get_store  # noqa: E402
from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools  # noqa: E402
from bean.runtime.estimation_tools import register_estimation_tools  # noqa: E402

SCHEMA = "bean.lab035.longitudinal_growth.v1"


def drift_tasks(seed, n, prefix):
    rng = random.Random(f"drift:{seed}")
    plain = cad_tasks("cad-plate", seed, n, prefix)
    bad = cad_tasks("cad-undeclared", seed + 1, n, prefix + "u")
    out = [b if rng.random() < 0.4 else p for p, b in zip(plain, bad)]
    for t in out:
        t.family = "cad-drift"
    return out


def make(family, seed, n, prefix):
    return {"spatial": lambda: lab.spatial_tasks(seed, n, prefix=prefix),
            "math": lambda: lab.math_tasks(seed, n, prefix=prefix),
            "cad-plate": lambda: cad_tasks("cad-plate", seed, n, prefix),
            "fea": lambda: lab.fea_tasks(seed, n, prefix=prefix),
            "cad-drift": lambda: drift_tasks(seed, n, prefix),
            "periodic": lambda: lab.periodic_tasks(seed, n, prefix=prefix),
            "tight": lambda: [Tight(t) for t in lab.spatial_tasks(seed + 7, n, prefix=prefix)]}[family]()


SESSIONS = [
    {"new": ["spatial", "math"], "cad": True},
    {"new": ["cad-plate"], "cad": True},
    {"new": ["fea"], "cad": True},
    {"new": [], "cad": False},
    {"new": ["cad-drift"], "cad": True},
    {"new": ["periodic", "tight"], "cad": True},
]
NEEDS_CAD = {"cad-plate", "cad-drift"}


def costs_for(family, cad):
    c = method_costs()
    if family in NEEDS_CAD and not cad:
        # Without EZ-CAD there is no exact method; lessons may still pick "fine",
        # which is unreachable, so only the cheap tools and asking remain.
        return {k: v for k, v in c.items() if k in ("coarse", "richardson", ASK)}
    return c


def run_arm(ex, selector, task, costs, explore, learn):
    obs, ctx, raw, _, _ = features(task, ex.registry, ex.obs)
    m, plan = selector.choose(ctx, costs, family=task.family, explore=explore)
    out = ex.run(task, m)
    if learn:
        selector.record(trial_id=task.task_id, context=ctx, method=m, family=task.family,
                        correct=out["correct"], cost=out["cost"], reward=out["reward"], predicted=plan)
    return m, out


def evaluate(ex, selector, fams, cad):
    res = {}
    for fam, tasks in fams.items():
        costs = costs_for(fam, cad)
        sel, oracle, fixed = [], [], {m: [] for m in costs}
        for t in tasks:
            m, out = run_arm(ex, selector, t, costs, explore=False, learn=False)
            sel.append(out["reward"])
            per = {mm: ex.run(t, mm)["reward"] for mm in costs}
            for mm, r in per.items():
                fixed[mm].append(r)
            oracle.append(max(per.values()))
        res[fam] = {"selector": round(statistics.fmean(sel), 3), "oracle": round(statistics.fmean(oracle), 3),
                    "best_fixed": round(max(statistics.fmean(v) for v in fixed.values()), 3),  # in hindsight, on these tasks
                    "best_fixed_method": max(fixed, key=lambda k: statistics.fmean(fixed[k]))}
    return res


def curriculum(selector, seen, new, budget):
    """BEAN allocates practice from its OWN record: low reward and high uncertainty get more."""
    rep = selector.report()["methods"]
    need = {}
    for fam in seen:
        rewards, sds = [], []
        for m, row in rep.items():
            if fam in row["accuracy_by_family"]:
                rewards.append(row["mean_reward"])
        need[fam] = 1.0
        fam_rewards = [e["reward"] for e in selector.journal.events("bean.method_selection.trial.v1")
                       if e["family"] == fam][-60:]
        if fam_rewards:
            need[fam] = max(0.2, 10.0 - statistics.fmean(fam_rewards)) / 10.0
    for fam in new:
        need[fam] = max(need.values(), default=1.0) * 1.5
    total = sum(need.values())
    alloc = {f: max(8, round(budget * v / total)) for f, v in need.items()}
    return alloc, {f: round(v, 3) for f, v in need.items()}


def run_seed(seed, budget, n_test):
    full = ToolRegistry()
    register_estimation_tools(full)
    coverage = register_ecosystem_tools(full)
    if "ez-cad.inspect" not in full.tools or "ez-fea.axial_bar_solve" not in full.tools:
        raise RuntimeError("Lab035 needs EZ-CAD and EZ-FEA manifests importable")
    no_cad = ToolRegistry()
    no_cad.tools = {k: v for k, v in full.tools.items() if not k.startswith("ez-cad.")}
    seen, sessions, prev = [], [], {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for s, spec in enumerate(SESSIONS, 1):
            registry = full if spec["cad"] else no_cad
            cycle, selector, neural = open_all(work, registry, seed)   # restart from disk
            digest_start = selector.digest()
            ex = Executor(registry, cycle, neural)
            record = {"session": s, "cad_available": spec["cad"], "new_families": spec["new"],
                      "selector_digest_at_start": digest_start}
            # zero-shot transfer: the new family before any practice on it
            if spec["new"] and seen:
                record["zero_shot"] = evaluate(ex, selector, {f: make(f, seed * 100 + s, n_test, f"Z{s}-{f}-")
                                                              for f in spec["new"]}, spec["cad"])
            seen += [f for f in spec["new"] if f not in seen]
            alloc, need = curriculum(selector, [f for f in seen if f not in spec["new"]], spec["new"], budget)
            record["curriculum"] = {"allocation": alloc, "need_from_own_scoreboard": need}
            stream = [t for f, k in alloc.items() for t in make(f, seed * 1000 + s, k, f"P{s}-{f}-")]
            random.Random(f"{seed}:{s}").shuffle(stream)
            rewards, asks, conflicts = [], 0, 0
            for t in stream:
                m, out = run_arm(ex, selector, t, costs_for(t.family, spec["cad"]), explore=True, learn=True)
                rewards.append(out["reward"])
                asks += m == ASK
                if not isinstance(t, Tight) and not (t.family in NEEDS_CAD and not spec["cad"]):
                    cycle.run(t, learn=True)
            record["practice"] = {"tasks": len(stream), "mean_reward": round(statistics.fmean(rewards), 3),
                                  "asks": asks}
            record["held_out"] = evaluate(ex, selector, {f: make(f, seed * 10000 + s, n_test, f"H{s}-{f}-")
                                                        for f in seen}, spec["cad"])
            record["regressions"] = [f for f in seen if f in prev and
                                     record["held_out"][f]["selector"] < prev[f] - 2.0]
            record["conflicts_total"] = len(selector.report()["conflicts"])
            record["selector_digest_at_end"] = selector.digest()
            record["selector_trials"] = len(selector.trials)
            prev = {f: v["selector"] for f, v in record["held_out"].items()}
            selector.close()
            cycle.close()
            get_store().close()
            sessions.append(record)
            print(seed, s, {f: (v["selector"], v["best_fixed"], v["oracle"]) for f, v in record["held_out"].items()},
                  record.get("zero_shot", {}) and {f: v["selector"] for f, v in record["zero_shot"].items()},
                  record["regressions"], flush=True)
    return {"schema": SCHEMA, "seed": seed, "budget_per_session": budget, "tests_per_family": n_test,
            "tools": {c["program"]: c["status"] for c in coverage}, "sessions": sessions}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default="1,2,3,4")
    p.add_argument("--budget", type=int, default=120)
    p.add_argument("--test", type=int, default=30)
    p.add_argument("--output", default="experiments/learning_integrity/evidence/lab035")
    a = p.parse_args(argv)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    for seed in map(int, a.seeds.split(",")):
        target = out / f"seed{seed}.json"
        if not target.exists():
            target.write_text(json.dumps(run_seed(seed, a.budget, a.test), sort_keys=True) + "\n")


if __name__ == "__main__":
    sys.exit(main())
