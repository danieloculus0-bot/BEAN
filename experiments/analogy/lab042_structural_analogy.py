"""Lab042: analogy from task descriptions before any outcome. Implements PREREGISTRATION_LAB042.md."""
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
from lab041_analogy import ARCHETYPES, COSTS, SPENT, draw  # noqa: E402
from bean.learning.method_selection import ASK, MethodSelector  # noqa: E402

SCHEMA = "bean.lab042.structural_analogy.v1"
TRUE_FEATURES = {"robust": (0, 0), "brittle": (0, 1), "treacherous": (1, None)}


def families(seed, world, prefix, per):
    kinds = [k for k in ("brittle", "robust", "treacherous") for _ in range(per)]
    order = sorted(range(len(kinds)), key=lambda i: draw(seed, world, prefix, "name", i))
    out = {}
    for i, kind in enumerate(kinds):
        name = f"{prefix}{order[i]}"
        periodic, tight = TRUE_FEATURES[kind]
        if tight is None:
            tight = int(draw(seed, world, name, "tight") < 0.5)
        if world == "null":
            feats = {f: int(draw(seed, world, name, f, "rand") < 0.5) for f in ("periodic", "tight", "vendor")}
        else:
            flip = lambda v, f: v if draw(seed, world, name, f, "noise") < 0.9 else 1 - v  # noqa: E731
            feats = {"periodic": flip(periodic, "periodic"), "tight": flip(tight, "tight"),
                     "vendor": int(draw(seed, world, name, "vendor") < 0.5)}
        out[name] = {"archetype": kind, "features": feats}
    return out


def step(sel, seed, world, fam, arch, i):
    hard = int(draw(seed, world, fam, i, "hard") < 0.5)
    ctx = {"hard": hard}
    m, plan = sel.choose(ctx, COSTS, family=fam, explore=True)
    if m == ASK:
        ok, reward = None, -SPENT[ASK]
    else:
        ok = draw(seed, world, fam, i, m) < ARCHETYPES[arch][m][hard]
        reward = (10.0 if ok else -20.0) - SPENT[m]
    sel.record(trial_id=f"{fam}-{i}", context=ctx, method=m, family=fam, correct=ok, cost=SPENT[m],
               reward=reward, predicted=plan)
    a = plan["methods"]["fast"].get("analogy")
    return {"i": i, "method": m, "reward": reward, "analogy_kind": a and a["kind"]}


def run(seed, world, work, relevance=False):
    train, test = families(seed, world, "T", 4), families(seed, world, "N", 2)
    path = work / f"train-{world}.sqlite"
    sel = MethodSelector(path, seed=seed, court=False)
    for fam, d in train.items():
        sel.describe(fam, d["features"])
    for i in range(60):
        for fam, d in sorted(train.items()):
            step(sel, seed, world, fam, d["archetype"], i)
    sel.close()
    arms, predictive = {}, None
    for arm in ("none", "outcome", "structural"):
        p = work / f"{world}-{arm}.sqlite"
        shutil.copy(path, p)
        s = MethodSelector(p, seed=seed, court=False, analogy=arm != "none",
                           analogy_relevance=relevance and arm == "structural")
        if arm == "structural":
            for fam, d in test.items():
                s.describe(fam, d["features"])
            if relevance:
                rel = s.relevant_features()
                predictive = sorted(f for f, v in rel.items() if v["relevant"])
            else:
                predictive = s.descriptions_predictive()["predictive"]
        elif arm == "outcome":
            s.descriptions = {}          # descriptions ignored: outcome analogy only
        rows = {}
        for i in range(20):
            for fam, d in sorted(test.items()):
                rows.setdefault(fam, []).append(step(s, seed, world, fam, d["archetype"], i))
        s.close()
        arms[arm] = rows
    return {"train": train, "test": test, "arms": arms, "descriptions_predictive": predictive}


def mean_first(rows_by_fam, n):
    return statistics.fmean(r["reward"] for rows in rows_by_fam.values() for r in rows[:n])


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    g1 = [mean_first(r["worlds"]["descriptive"]["arms"]["structural"], 5)
          - mean_first(r["worlds"]["descriptive"]["arms"]["outcome"], 5) for r in runs]
    g2 = [mean_first(r["worlds"]["descriptive"]["arms"]["structural"], 10)
          - mean_first(r["worlds"]["descriptive"]["arms"]["none"], 10) for r in runs]
    g3 = [mean_first(r["worlds"]["null"]["arms"]["structural"], 10)
          - mean_first(r["worlds"]["null"]["arms"]["outcome"], 10) for r in runs]
    res = {"seeds": len(runs),
           "G1": {"seeds_better": sum(d > 0 for d in g1), "mean_diff": round(statistics.fmean(g1), 4),
                  "pass": sum(d > 0 for d in g1) >= 16},
           "G2": {"seeds_better": sum(d > 0 for d in g2), "mean_diff": round(statistics.fmean(g2), 4),
                  "pass": sum(d > 0 for d in g2) >= 16},
           "G3": {"null_mean_diff": round(statistics.fmean(g3), 4), "pass": statistics.fmean(g3) >= -0.5},
           "relevant_features": {w: {f: sum(f in (r["worlds"][w]["descriptions_predictive"] or [])
                                            for r in runs if isinstance(r["worlds"][w]["descriptions_predictive"], list))
                                        for f in ("periodic", "tight", "vendor")} for w in ("descriptive", "null")},
           "descriptions_judged_predictive": {
               "descriptive": sum(bool(r["worlds"]["descriptive"]["descriptions_predictive"]) for r in runs),
               "null": sum(bool(r["worlds"]["null"]["descriptions_predictive"]) for r in runs)}}
    res["all_pass"] = all(res[k]["pass"] for k in ("G1", "G2", "G3"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default=",".join(str(i) for i in range(1, 21)))
    p.add_argument("--output", default=str(HERE / "evidence_lab042"))
    p.add_argument("--evaluate", action="store_true")
    p.add_argument("--relevance", action="store_true", help="Lab043: learn which description features matter")
    a = p.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        res = evaluate(sorted(out.glob("seed*.json")))
        (out / "result.json").write_text(json.dumps(res, indent=2, sort_keys=True))
        print(json.dumps(res, indent=2, sort_keys=True))
        return
    for s in [int(x) for x in a.seeds.split(",")]:
        with tempfile.TemporaryDirectory() as tmp:
            r = {"schema": SCHEMA, "seed": s, "preregistration": "experiments/analogy/PREREGISTRATION_LAB042.md",
                 "relevance": a.relevance,
                 "worlds": {w: run(s, w, Path(tmp), a.relevance) for w in ("descriptive", "null")}}
        (out / f"seed{s}.json").write_text(json.dumps(r, sort_keys=True))
        print(s, r["worlds"]["descriptive"]["descriptions_predictive"], r["worlds"]["null"]["descriptions_predictive"],
              flush=True)


if __name__ == "__main__":
    main()
