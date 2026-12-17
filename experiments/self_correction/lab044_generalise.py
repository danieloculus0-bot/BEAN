"""Lab044: generalising a lesson about a feedback source, and taking it back. Implements PREREGISTRATION_LAB044.md."""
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
from bean.relationship.trust_model import TrustModel
from bean.world.model_store import ModelStore

HERE = Path(__file__).resolve().parent
SCHEMA = "bean.lab044.generalise.v1"
TRUTH = {"fast": 0.9, "careful": 0.95}


def run_arm(seed, world, generalize, work):
    init_store(str(work / f"{world}-{generalize}.sqlite3"))
    bootstrap_identity()
    session = begin_session()
    ModelStore()
    path = work / f"sel-{world}-{generalize}.sqlite"
    sel = MethodSelector(path, seed=seed, court=False)
    sk = SelfKnowledge({"selector": path}, selector=sel, trust_model=TrustModel(), self_correct=True,
                       generalize=generalize)
    rows, actions = [], []
    for fam_i in range(4):
        fam = f"F{fam_i + 1}"
        faulty = fam_i < 3 or world == "transfer"
        for i in range(100):
            ctx = {"kind": i % 2}
            src = "honest" if draw(seed, world, fam, i, "src") < 0.6 else "checker"
            m, plan = sel.choose(ctx, COSTS, family=fam, explore=True)
            shadow = None
            if m == ASK:
                true_ok, reported = None, None
                fast_ok = draw(seed, world, fam, i, "fast") < TRUTH["fast"]
                shadow = {"fast": False if (src == "checker" and faulty) else fast_ok}
                reward = -SPENT[ASK] - SPENT["fast"]
            else:
                true_ok = draw(seed, world, fam, i, m) < TRUTH[m]
                reported = False if (src == "checker" and faulty) else true_ok
                reward = (10.0 if true_ok else -20.0) - SPENT[m]
            sel.record(trial_id=f"{fam}-{i}", context=ctx, method=m, family=fam, correct=reported,
                       cost=-reward if m == ASK else SPENT[m], reward=reward, predicted=plan,
                       feedback_source=src, shadow=shadow)
            rows.append({"family": fam, "i": i, "method": m, "reward": reward})
            if (i + 1) % 5 == 0:
                actions += [dict(a, family_at=fam, trial=i) for a in sk.sync(session)["actions"]]
    revisions = [{k: r[k] for k in ("kind", "family", "method", "source")} for r in sel.revisions]
    sel.close()
    get_store().close()
    return {"rows": rows, "revisions": revisions, "actions": actions}


def run_seed(seed):
    with tempfile.TemporaryDirectory() as tmp:
        return {"schema": SCHEMA, "seed": seed,
                "preregistration": "experiments/self_correction/PREREGISTRATION_LAB044.md",
                "worlds": {w: {arm: run_arm(seed, w, arm == "generalise", Path(tmp))
                               for arm in ("local", "generalise")} for w in ("transfer", "null")}}


def fam4(rows, upto=100):
    return statistics.fmean(r["reward"] for r in rows if r["family"] == "F4" and r["i"] < upto)


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    p1 = [fam4(r["worlds"]["transfer"]["generalise"]["rows"], 50) - fam4(r["worlds"]["transfer"]["local"]["rows"], 50)
          for r in runs]
    p2 = [fam4(r["worlds"]["null"]["generalise"]["rows"]) - fam4(r["worlds"]["null"]["local"]["rows"]) for r in runs]
    generalised = [r for r in runs if any(v["kind"] == "distrust_source" and v["family"] == "*"
                                          for v in r["worlds"]["null"]["generalise"]["revisions"])]
    lifted = sum(any(v["kind"] == "trust_source" and v["family"] == "F4"
                     for v in r["worlds"]["null"]["generalise"]["revisions"]) for r in generalised)
    gen_transfer = sum(any(v["kind"] == "distrust_source" and v["family"] == "*"
                           for v in r["worlds"]["transfer"]["generalise"]["revisions"]) for r in runs)
    res = {"seeds": len(runs),
           "P1": {"seeds_better": sum(d > 0 for d in p1), "mean_diff": round(statistics.fmean(p1), 4),
                  "pass": sum(d > 0 for d in p1) >= 16},
           "P2": {"mean_diff": round(statistics.fmean(p2), 4), "pass": statistics.fmean(p2) >= -0.5},
           "P3": {"generalised_seeds": len(generalised), "lifted": lifted,
                  "pass": bool(generalised) and lifted / len(generalised) >= 0.75},
           "generalised_before_family4_transfer_world": gen_transfer}
    res["all_pass"] = all(res[k]["pass"] for k in ("P1", "P2", "P3"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default=",".join(str(i) for i in range(1, 21)))
    p.add_argument("--output", default=str(HERE / "evidence_lab044"))
    p.add_argument("--evaluate", action="store_true")
    a = p.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        res = evaluate(sorted(out.glob("seed*.json")))
        (out / "result.json").write_text(json.dumps(res, indent=2, sort_keys=True))
        print(json.dumps(res, indent=2, sort_keys=True))
        return
    for s in [int(x) for x in a.seeds.split(",")]:
        (out / f"seed{s}.json").write_text(json.dumps(run_seed(s), sort_keys=True))
        print(s, flush=True)


if __name__ == "__main__":
    main()
