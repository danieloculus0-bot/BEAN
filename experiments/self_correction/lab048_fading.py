"""Lab048: vigilance that fades when changes stop. Implements PREREGISTRATION_LAB048.md."""
from __future__ import annotations

import argparse
import json
import statistics
import tempfile
from pathlib import Path

from lab046_patterns import run_arm

HERE = Path(__file__).resolve().parent
SCHEMA = "bean.lab048.fading.v1"
WORLDS = {"settled": "stationary", "change": "change"}   # lab046 world names
LATE = {f"F{i}" for i in range(4, 13)}
LAST = {f"F{i}" for i in range(9, 13)}


def run_seed(seed):
    out = {"schema": SCHEMA, "seed": seed, "preregistration": "experiments/self_correction/PREREGISTRATION_LAB048.md",
           "worlds": {}}
    with tempfile.TemporaryDirectory() as tmp:
        for name, w in WORLDS.items():
            arms = {}
            for arm, patterns, window in (("none", False, None), ("persistent", True, None), ("fading", True, 6)):
                d = Path(tmp) / f"{name}-{arm}"
                d.mkdir()
                arms[arm] = run_arm(seed, w, patterns, d, own_methods=True, pattern_window=window, families=12)
            out["worlds"][name] = arms
    return out


def after_change(arm):
    return statistics.fmean(r["reward"] for r in arm["rows"] if r["family"] in LATE
                            and arm["changes"][r["family"]] <= r["i"] < arm["changes"][r["family"]] + 15)


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    s1 = sum(not r["worlds"]["settled"]["fading"]["expects_change_at_end"] for r in runs)
    s1p = sum(not r["worlds"]["settled"]["persistent"]["expects_change_at_end"] for r in runs)
    s2a = sum(r["worlds"]["change"]["fading"]["expects_change_at_end"] for r in runs)
    s2d = [after_change(r["worlds"]["change"]["fading"]) - after_change(r["worlds"]["change"]["none"]) for r in runs]
    checks = {a: statistics.fmean(sum(1 for x in r["worlds"]["settled"][a]["rows"]
                                      if x["family"] in LAST and x.get("early_sync")) for r in runs)
              for a in ("persistent", "fading")}
    settled_reward = {a: round(statistics.fmean(statistics.fmean(x["reward"] for x in r["worlds"]["settled"][a]["rows"]
                                                                 if x["family"] in LATE) for r in runs), 4)
                      for a in ("none", "persistent", "fading")}
    res = {"seeds": len(runs),
           "S1": {"fading_not_vigilant": s1, "persistent_not_vigilant": s1p, "pass": s1 >= 18},
           "S2": {"fading_vigilant": s2a, "seeds_better_than_none": sum(d > 0 for d in s2d),
                  "mean_diff": round(statistics.fmean(s2d), 4), "pass": s2a >= 18 and sum(d > 0 for d in s2d) >= 15},
           "S3": {"surprise_checks_families_9_12": checks, "pass": checks["fading"] < checks["persistent"]},
           "settled_world_mean_reward_families_4_12": settled_reward}
    res["all_pass"] = all(res[k]["pass"] for k in ("S1", "S2", "S3"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default=",".join(str(i) for i in range(41, 61)))
    p.add_argument("--output", default=str(HERE / "evidence_lab048"))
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
