"""Lab041: analogical transfer between task families. Implements experiments/analogy/PREREGISTRATION.md."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import statistics
import tempfile
from pathlib import Path

from bean.learning.method_selection import ASK, MethodSelector

HERE = Path(__file__).resolve().parent
SCHEMA = "bean.lab041.analogy.v1"
COSTS = {"fast": 1.0, "careful": 6.0, ASK: None}
SPENT = {"fast": 1.0, "careful": 6.0, ASK: 1.0}
ARCHETYPES = {
    "brittle": {"fast": (0.95, 0.10), "careful": (0.95, 0.95)},
    "robust": {"fast": (0.95, 0.95), "careful": (0.95, 0.95)},
    "treacherous": {"fast": (0.10, 0.10), "careful": (0.90, 0.90)},
}


def draw(*key):
    h = hashlib.sha256(json.dumps(key).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2 ** 64


def families(seed, world, prefix):
    kinds = ["robust"] * 6 if world == "null" else ["brittle", "brittle", "robust", "robust", "treacherous", "treacherous"]
    # family names carry no archetype information
    order = sorted(range(6), key=lambda i: draw(seed, world, prefix, "name", i))
    return {f"{prefix}{order[i]}": kinds[i] for i in range(6)}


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
    return {"i": i, "method": m, "correct": ok, "reward": reward, "analogy": plan["methods"].get(m, {}).get("analogy")
            if m != ASK else plan["methods"]["fast"].get("analogy")}


def run(seed, world, work):
    train, test = families(seed, world, "T"), families(seed, world, "N")
    path = work / f"train-{world}.sqlite"
    sel = MethodSelector(path, seed=seed, court=False)
    for i in range(60):
        for fam, arch in sorted(train.items()):
            step(sel, seed, world, fam, arch, i)
    sel.close()
    arms = {}
    for arm, analogy in (("none", False), ("analogy", True)):
        p = work / f"{world}-{arm}.sqlite"
        shutil.copy(path, p)
        s = MethodSelector(p, seed=seed, court=False, analogy=analogy)
        rows = {}
        for i in range(20):
            for fam, arch in sorted(test.items()):
                rows.setdefault(fam, []).append(step(s, seed, world, fam, arch, i))
        s.close()
        arms[arm] = rows
    return {"train": train, "test": test, "arms": arms}


def run_seed(seed):
    with tempfile.TemporaryDirectory() as tmp:
        return {"schema": SCHEMA, "seed": seed, "preregistration": "experiments/analogy/PREREGISTRATION.md",
                "worlds": {w: run(seed, w, Path(tmp)) for w in ("archetypes", "null")}}


def first10(rows_by_fam):
    return statistics.fmean(r["reward"] for rows in rows_by_fam.values() for r in rows[:10])


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    diffs, nulls, uses, right = [], [], 0, 0
    for r in runs:
        w = r["worlds"]["archetypes"]
        diffs.append(first10(w["arms"]["analogy"]) - first10(w["arms"]["none"]))
        for fam, rows in w["arms"]["analogy"].items():
            for x in rows:
                if x.get("analogy"):
                    uses += 1
                    right += {**w["train"], **w["test"]}[x["analogy"]["family"]] == w["test"][fam]
        n = r["worlds"]["null"]
        nulls.append(first10(n["arms"]["analogy"]) - first10(n["arms"]["none"]))
    res = {"seeds": len(runs),
           "F1": {"seeds_better": sum(d > 0 for d in diffs), "mean_diff": round(statistics.fmean(diffs), 4),
                  "pass": sum(d > 0 for d in diffs) >= 16},
           "F2": {"applications": uses, "same_archetype": right,
                  "share": round(right / uses, 4) if uses else None, "pass": bool(uses) and right / uses >= 0.8},
           "F3": {"null_mean_diff": round(statistics.fmean(nulls), 4), "pass": statistics.fmean(nulls) >= -0.5}}
    res["all_pass"] = all(res[k]["pass"] for k in ("F1", "F2", "F3"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default=",".join(str(i) for i in range(1, 21)))
    p.add_argument("--output", default=str(HERE / "evidence"))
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
