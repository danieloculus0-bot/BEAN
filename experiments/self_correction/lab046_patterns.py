"""Lab046: a learned pattern makes BEAN check for change sooner. Implements PREREGISTRATION_LAB046.md."""
from __future__ import annotations

import argparse
import json
import statistics
import tempfile
from pathlib import Path

from lab039_self_correction import COSTS, SPENT, draw
from bean.cognition.self_knowledge import SelfKnowledge
from bean.learning.method_selection import ASK, MethodSelector
from bean.memory.identity import bootstrap_identity
from bean.memory.session import begin_session
from bean.memory.store import get_store, init_store
from bean.world.model_store import ModelStore

HERE = Path(__file__).resolve().parent
SCHEMA = "bean.lab046.patterns.v1"


def run_arm(seed, world, patterns, work, own_methods=False, pattern_window=None, families=8):
    init_store(str(work / f"{world}-{patterns}.sqlite3"))
    bootstrap_identity()
    session = begin_session()
    ModelStore()
    path = work / f"sel-{world}-{patterns}.sqlite"
    sel = MethodSelector(path, seed=seed, court=False)
    sk = SelfKnowledge({"selector": path}, selector=sel, self_correct=True, use_patterns=patterns,
                       pattern_window=pattern_window)       # None: Lab046/047 behaviour (never fades)
    rows, changes, early_syncs = [], {}, 0
    for fi in range(families):
        fam = f"F{fi + 1}"
        change = 20 + int(draw(seed, world, fam, "change") * 16)
        drifting = fi < 3 or world == "change"
        if drifting:
            changes[fam] = change
        for i in range(60):
            ctx = {"kind": i % 2}
            p_fast = (0.95 if i < change else 0.05) if drifting else 0.85
            fastm = f"fast_{fam}" if own_methods else "fast"     # Lab047: each family's own quick tool
            truth = {fastm: p_fast, "careful": 0.95}
            costs = {fastm: 1.0, "careful": 6.0, ASK: None}
            spent = {fastm: 1.0, "careful": 6.0, ASK: SPENT[ASK]}
            m, plan = sel.choose(ctx, costs, family=fam, explore=True)
            if m == ASK:
                ok, reward = None, -spent[ASK]
            else:
                ok = draw(seed, world, fam, i, "fast" if m == fastm else m) < truth[m]
                reward = (10.0 if ok else -20.0) - spent[m]
            sel.record(trial_id=f"{fam}-{i}", context=ctx, method=m, family=fam, correct=ok, cost=spent[m],
                       reward=reward, predicted=plan)
            rows.append({"family": fam, "i": i, "method": m, "reward": reward})
            surprising = ok is False and (plan["methods"][m].get("p_success") or 0) >= 0.8
            if (i + 1) % 5 == 0:
                sk.sync(session)
            elif surprising and sk.expects_change():
                early_syncs += 1
                rows[-1]["early_sync"] = True
                sk.sync(session)
    revisions = [{k: r[k] for k in ("kind", "family", "method", "before_index")} for r in sel.revisions]
    expects = sk.expects_change()
    sel.close()
    get_store().close()
    return {"rows": rows, "changes": changes, "revisions": revisions, "early_syncs": early_syncs,
            "expects_change_at_end": expects}


def run_seed(seed, own_methods=False):
    with tempfile.TemporaryDirectory() as tmp:
        return {"schema": SCHEMA, "seed": seed, "preregistration": "experiments/self_correction/PREREGISTRATION_LAB046.md",
                "worlds": {w: {arm: run_arm(seed, w, arm == "patterns", Path(tmp), own_methods)
                               for arm in ("none", "patterns")}
                           for w in ("change", "stationary")}}


LATER = {f"F{i}" for i in range(4, 9)}


def after_change(arm):
    return statistics.fmean(r["reward"] for r in arm["rows"] if r["family"] in LATER
                            and arm["changes"][r["family"]] <= r["i"] < arm["changes"][r["family"]] + 15)


def later(arm):
    return statistics.fmean(r["reward"] for r in arm["rows"] if r["family"] in LATER)


def forgets(arm):
    return sum(1 for v in arm["revisions"] if v["kind"] == "forget_before" and v["family"] in LATER)


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    r1 = [after_change(r["worlds"]["change"]["patterns"]) - after_change(r["worlds"]["change"]["none"]) for r in runs]
    r2 = [later(r["worlds"]["stationary"]["patterns"]) - later(r["worlds"]["stationary"]["none"]) for r in runs]
    fp = statistics.fmean(forgets(r["worlds"]["stationary"]["patterns"]) for r in runs)
    fn = statistics.fmean(forgets(r["worlds"]["stationary"]["none"]) for r in runs)
    res = {"seeds": len(runs),
           "R1": {"seeds_better": sum(d > 0 for d in r1), "mean_diff": round(statistics.fmean(r1), 4),
                  "pass": sum(d > 0 for d in r1) >= 15},
           "R2": {"mean_diff": round(statistics.fmean(r2), 4), "pass": statistics.fmean(r2) >= -0.5},
           "R3": {"forgets_patterns": fp, "forgets_none": fn, "pass": fp <= fn + 0.5},
           "pattern_established": {w: sum(r["worlds"][w]["patterns"]["expects_change_at_end"] for r in runs)
                                   for w in ("change", "stationary")},
           "early_syncs_mean": {w: statistics.fmean(r["worlds"][w]["patterns"]["early_syncs"] for r in runs)
                                for w in ("change", "stationary")}}
    res["all_pass"] = all(res[k]["pass"] for k in ("R1", "R2", "R3"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default=",".join(str(i) for i in range(1, 21)))
    p.add_argument("--output", default=str(HERE / "evidence_lab046"))
    p.add_argument("--evaluate", action="store_true")
    p.add_argument("--own-methods", action="store_true", help="Lab047: each family has its own quick method")
    a = p.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        res = evaluate(sorted(out.glob("seed*.json")))
        (out / "result.json").write_text(json.dumps(res, indent=2, sort_keys=True))
        print(json.dumps(res, indent=2, sort_keys=True))
        return
    for s in [int(x) for x in a.seeds.split(",")]:
        (out / f"seed{s}.json").write_text(json.dumps(run_seed(s, a.own_methods), sort_keys=True))
        print(s, flush=True)


if __name__ == "__main__":
    main()
