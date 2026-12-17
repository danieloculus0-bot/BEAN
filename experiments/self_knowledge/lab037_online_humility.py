"""Lab037 (exploratory, NOT pre-registered): does BEAN correct its overconfidence on new task kinds by use?

Lab036 found BEAN more uncertain on never-trained families but still overconfident there (Brier 0.33-0.41),
because it was frozen after training. In use BEAN records every outcome. This lab keeps Lab036's training and
restart, then works through the never-trained families *online* (choose -> act -> record), alongside a frozen
copy of the same trained journal that only predicts. Self-knowledge syncs every 5 tasks.

Measured per seed and family: Brier of BEAN's pre-action prediction (online vs frozen, same tasks and
methods only where both chose the same method is not required: each is scored on its own chosen method),
task success of the chosen method, tasks until a contradiction is filed / an uncertainty question is open.
Exploratory: thresholds were not fixed in advance, so nothing here is a ledger-grade claim.
"""
from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "learning_integrity"))
from lab036_self_knowledge import brier  # noqa: E402
from method_selection_lab import (ASK, Executor, features, method_costs, open_all,  # noqa: E402
                                  train_session, transfer_families)
from bean.cognition.self_knowledge import SelfKnowledge  # noqa: E402
from bean.cognition.uncertainty_garden import UncertaintyGarden  # noqa: E402
from bean.learning.method_selection import MethodSelector  # noqa: E402
from bean.memory.identity import bootstrap_identity  # noqa: E402
from bean.memory.session import begin_session  # noqa: E402
from bean.memory.store import get_store  # noqa: E402
from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools  # noqa: E402
from bean.runtime.estimation_tools import register_estimation_tools  # noqa: E402

SCHEMA = "bean.lab037.online_humility.v1"


def run_seed(seed, n_train, n_test):
    registry = ToolRegistry()
    register_estimation_tools(registry)
    register_ecosystem_tools(registry)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        train_session(work, registry, seed, n_train)
        get_store().close()
        shutil.copy(work / "selector.sqlite", work / "frozen.sqlite")
        cycle, selector, neural = open_all(work, registry, seed)
        bootstrap_identity()
        session = begin_session()
        frozen = MethodSelector(work / "frozen.sqlite", seed=seed, court=False)
        sk = SelfKnowledge({"selector": work / "selector.sqlite"})
        sk.sync(session)
        ex = Executor(registry, cycle, neural)
        fams = transfer_families(seed + 2000, n_test, registry)
        stream = [t for group in zip(*fams.values()) for t in group]       # interleaved, as in use
        rows, first_conflict, first_question = [], {}, {}
        for i, t in enumerate(stream):
            obs, ctx, raw, _, _ = features(t, registry, ex.obs)
            m, plan = selector.choose(ctx, method_costs(), family=t.family, explore=True)
            fm, fplan = frozen.choose(ctx, method_costs(), family=t.family, explore=False)
            out = ex.run(t, m)
            fout = out if fm == m else ex.run(t, fm)
            rec = selector.record(trial_id=t.task_id, context=ctx, method=m, family=t.family,
                                  correct=out["correct"], cost=out["cost"], reward=out["reward"], predicted=plan)
            k = sum(1 for r in rows if r["family"] == t.family) + 1
            if rec.get("conflict") and t.family not in first_conflict:
                first_conflict[t.family] = k
            rows.append({"family": t.family, "k": k, "method": m, "frozen_method": fm,
                         "p": plan["methods"][m].get("p_success"), "correct": out["correct"],
                         "p_frozen": fplan["methods"][fm].get("p_success"), "correct_frozen": fout["correct"]})
            if (i + 1) % 5 == 0:
                res = sk.sync(session)
                for c in res["changed"]:
                    if c.get("uncertainty_id") and c["level"] == "contradicted":
                        fam = c["key"].split(".")[-1]
                        for f in fams:
                            if f.replace("-", "_") == fam and f not in first_question:
                                first_question[f] = k
        open_q = len(UncertaintyGarden().open_uncertainties())
        for s in (selector, frozen):
            s.close()
        cycle.close()
        get_store().close()
    return {"schema": SCHEMA, "seed": seed, "exploratory": True, "n_train_per_family": n_train,
            "n_test_per_family": n_test, "first_conflict_task": first_conflict,
            "first_question_task": first_question, "open_questions_at_end": open_q, "rows": rows}


def summarize(runs, burn_in=10):
    fams = sorted({r["family"] for run in runs for r in run["rows"]})
    out = {}
    for fam in fams + ["ALL"]:
        per = []
        for run in runs:
            rs = [r for r in run["rows"] if (fam == "ALL" or r["family"] == fam) and r["k"] > burn_in]
            on = [r for r in rs if r["method"] != ASK and r["correct"] is not None]
            fz = [r for r in rs if r["frozen_method"] != ASK and r["correct_frozen"] is not None]
            if not on or not fz:
                continue
            per.append({"brier_online": brier([r["p"] for r in on], [float(r["correct"]) for r in on]),
                        "brier_frozen": brier([r["p_frozen"] for r in fz], [float(r["correct_frozen"]) for r in fz]),
                        "success_online": sum(r["correct"] for r in on) / len(rs),
                        "success_frozen": sum(r["correct_frozen"] for r in fz) / len(rs),
                        "asked_online": sum(r["method"] == ASK for r in rs) / len(rs)})
        if per:
            out[fam] = {k: round(statistics.fmean(p[k] for p in per), 4) for k in per[0]}
            out[fam]["seeds_online_better_brier"] = sum(p["brier_online"] < p["brier_frozen"] for p in per)
            out[fam]["seeds"] = len(per)
    detect = {}
    for run in runs:
        for f, k in run["first_question_task"].items():
            detect.setdefault(f, []).append(k)
    return {"after_task": burn_in, "families": out,
            "uncertainty_question_opened": {f: {"seeds": len(v), "median_task": statistics.median(v)}
                                            for f, v in detect.items()}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default="1,2,3,4,5")
    p.add_argument("--train", type=int, default=100)
    p.add_argument("--test", type=int, default=40)
    p.add_argument("--output", default=str(HERE / "evidence_lab037"))
    p.add_argument("--evaluate", action="store_true")
    a = p.parse_args()
    outdir = Path(a.output)
    outdir.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        runs = [json.load(open(f)) for f in sorted(outdir.glob("seed*.json"))]
        s = summarize(runs)
        (outdir / "summary.json").write_text(json.dumps(s, indent=2, sort_keys=True))
        print(json.dumps(s, indent=2, sort_keys=True))
        return
    for seed in [int(x) for x in a.seeds.split(",")]:
        r = run_seed(seed, a.train, a.test)
        (outdir / f"seed{seed}.json").write_text(json.dumps(r, sort_keys=True))
        print(seed, r["first_conflict_task"], r["first_question_task"], flush=True)


if __name__ == "__main__":
    main()
