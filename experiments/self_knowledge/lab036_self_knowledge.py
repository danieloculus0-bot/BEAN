"""Lab036: does BEAN know what it knows? Implements experiments/self_knowledge/PREREGISTRATION.md.

Run per seed; ``--evaluate`` judges the committed per-seed JSON against the
pre-registered criteria P1-P5 and writes RESULT.md (all values computed here).
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "learning_integrity"))
from method_selection_lab import (ASK, Executor, families, features, method_costs,  # noqa: E402
                                  open_all, train_session, transfer_families)
from bean.cognition.self_knowledge import SelfKnowledge  # noqa: E402
from bean.learning.method_selection import MethodSelector  # noqa: E402
from bean.memory.identity import bootstrap_identity  # noqa: E402
from bean.memory.session import begin_session  # noqa: E402
from bean.memory.store import get_store, init_store  # noqa: E402
from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools  # noqa: E402
from bean.runtime.estimation_tools import register_estimation_tools  # noqa: E402

SCHEMA = "bean.lab036.self_knowledge.v1"
PREREG = "experiments/self_knowledge/PREREGISTRATION.md"


def auc(scores, labels):
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys) if ys else None


def base_rate(selector_path):
    from bean.cognition.self_knowledge import read_journal
    ev = [e for e in read_journal(selector_path)["events"]
          if e.get("objective") == "bean.method_selection.trial.v1" and e["method"] != ASK and e["correct"] is not None]
    return sum(e["correct"] for e in ev) / len(ev), len(ev)


def run_seed(seed, n_train, n_test):
    registry = ToolRegistry()
    register_estimation_tools(registry)
    coverage = register_ecosystem_tools(registry)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "nullrun").mkdir()
        train = train_session(work, registry, seed, n_train)                       # 1. experience
        train_session(work / "nullrun", registry, seed, n_train, shuffled=True)    # 2. null twin
        # 3. restart: everything from disk
        cycle, selector, neural = open_all(work, registry, seed)
        bootstrap_identity()
        session = begin_session()
        restored = selector.digest() == train["digests"]["selector"]
        null = MethodSelector(work / "nullrun" / "selector_null.sqlite", seed=seed, court=False)
        cold = MethodSelector(work / "cold.sqlite", seed=seed, court=False)
        sk = SelfKnowledge({"selector": work / "selector.sqlite"})
        first_sync = sk.sync(session)
        second_sync = sk.sync(session)
        base, base_n = base_rate(work / "selector.sqlite")
        ex = Executor(registry, cycle, neural)
        groups = {"trained": families(seed + 1000, n_test, registry, "un"),
                  "never_trained": transfer_families(seed + 2000, n_test, registry)}
        rows = []
        for group, fams in groups.items():
            for fam, tasks in fams.items():
                for t in tasks:
                    obs, ctx, raw, _, _ = features(t, registry, ex.obs)
                    m, plan = selector.choose(ctx, method_costs(), family=t.family, explore=False)
                    if m == ASK:
                        rows.append({"group": group, "family": fam, "method": m, "asked": True})
                        continue
                    pred = plan["methods"][m]
                    out = ex.run(t, m)
                    rows.append({"group": group, "family": fam, "method": m, "asked": False,
                                 "p_bean": pred["p_success"], "sd_bean": pred["sd"],
                                 "p_null": null.posterior(m, ctx, t.family)["p_success"],
                                 "p_cold": cold.posterior(m, ctx, t.family)["p_success"],
                                 "p_base": base, "correct": bool(out["correct"])})
        ignorance = {}
        for fam in groups["never_trained"]:
            q = sk.query(fam)
            slug = fam.replace("-", "_")
            ignorance[fam] = [b["key"] for bucket in q["beliefs"].values() for b in bucket
                              if slug in b["key"] and b["key"].startswith("self.competence")]
        for s in (selector, null, cold):
            s.close()
        cycle.close()
        get_store().close()
    return {"schema": SCHEMA, "seed": seed, "preregistration": PREREG, "n_train_per_family": n_train,
            "n_test_per_family": n_test,
            "tools": {c["program"]: c["status"] for c in coverage},
            "restart_selector_digest_equal": restored, "first_sync_events": first_sync["events_logged"],
            "second_sync_events": second_sync["events_logged"], "base_rate": base, "base_rate_trials": base_n,
            "family_specific_beliefs_on_never_trained": ignorance, "rows": rows}


def summarize(run):
    out = {}
    for group in ("trained", "never_trained"):
        r = [x for x in run["rows"] if x["group"] == group and not x["asked"]]
        ys = [1.0 if x["correct"] else 0.0 for x in r]
        out[group] = {"answered": len(r), "asked": sum(1 for x in run["rows"] if x["group"] == group and x["asked"]),
                      "success_rate": sum(ys) / len(ys) if ys else None,
                      **{f"brier_{k}": brier([x[f"p_{k}"] for x in r], ys) for k in ("bean", "base", "cold", "null")},
                      "auc_bean": auc([x["p_bean"] for x in r], ys),
                      "mean_sd_bean": statistics.fmean(x["sd_bean"] for x in r) if r else None}
    return out


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    S = {r["seed"]: summarize(r) for r in runs}
    seeds = sorted(S)
    t = {s: S[s]["trained"] for s in seeds}
    nt = {s: S[s]["never_trained"] for s in seeds}
    gain = [t[s]["brier_base"] - t[s]["brier_bean"] for s in seeds]
    rng = random.Random(1729)
    boots = sorted(statistics.fmean(gain[rng.randrange(len(gain))] for _ in gain) for _ in range(4000))
    ci = (boots[100], boots[3899])
    aucs = [t[s]["auc_bean"] for s in seeds if t[s]["auc_bean"] is not None]
    p1 = sum(g > 0 for g in gain) >= 7 and ci[0] > 0
    mean_auc = statistics.fmean(aucs) if aucs else None
    p2 = mean_auc is not None and mean_auc >= 0.65
    p3a = sum(nt[s]["mean_sd_bean"] > t[s]["mean_sd_bean"] for s in seeds)
    p3b = all(not any(v for v in r["family_specific_beliefs_on_never_trained"].values()) for r in runs)
    null_beats = sum(t[s]["brier_null"] < t[s]["brier_base"] for s in seeds)
    cold_worse = sum(t[s]["brier_cold"] > t[s]["brier_bean"] for s in seeds)
    p5 = (sum(r["restart_selector_digest_equal"] for r in runs), sum(r["second_sync_events"] == 0 for r in runs))
    crit = {
        "P1_calibration_beats_base_rate": {"pass": p1, "seeds_better": sum(g > 0 for g in gain), "of": len(seeds),
                                           "mean_brier_gain": statistics.fmean(gain), "bootstrap95": ci},
        "P2_discrimination_auc": {"pass": p2, "mean_auc": mean_auc, "per_seed": aucs},
        "P3_knows_its_ignorance": {"pass": p3a >= 8 and p3b, "seeds_sd_higher_on_never_trained": p3a,
                                   "no_family_specific_beliefs_on_never_trained": p3b},
        "P4_controls_fail": {"pass": (len(seeds) - null_beats) >= 7 and cold_worse >= 9,
                             "null_beats_base_rate_seeds": null_beats, "cold_worse_than_bean_seeds": cold_worse},
        "P5_continuity": {"pass": p5 == (len(seeds), len(seeds)), "digest_equal_seeds": p5[0],
                          "zero_event_resync_seeds": p5[1]},
    }
    return crit, S


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default="1,2,3,4,5,6,7,8,9,10")
    p.add_argument("--train", type=int, default=100)
    p.add_argument("--test", type=int, default=40)
    p.add_argument("--output", default=str(HERE / "evidence"))
    p.add_argument("--evaluate", action="store_true")
    a = p.parse_args(argv)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        crit, S = evaluate(sorted(out.glob("seed*.json")))
        lines = ["# Lab036 result: does BEAN know what it knows?\n",
                 f"Judged against [{PREREG}](PREREGISTRATION.md), committed before any run. Generated by "
                 "`lab036_self_knowledge.py --evaluate` from the per-seed JSON in `evidence/`.\n",
                 "| Criterion | Pass | Measured |", "|---|---|---|"]
        for k, v in crit.items():
            lines.append(f"| {k} | **{'yes' if v['pass'] else 'NO'}** | "
                         + "; ".join(f"{kk}={json.dumps(vv) if not isinstance(vv, float) else f'{vv:.4f}'}"
                                     for kk, vv in v.items() if kk != "pass") + " |")
        lines += ["", "Per seed (held-out tasks BEAN answered):", "",
                  "| Seed | group | answered | asked | success | Brier BEAN | base rate | cold | null | AUC | mean sd |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        f = lambda v: "n/a" if v is None else f"{v:.3f}"  # noqa: E731
        for s, g in sorted(S.items()):
            for grp, v in g.items():
                lines.append(f"| {s} | {grp} | {v['answered']} | {v['asked']} | {f(v['success_rate'])} | "
                             f"{f(v['brier_bean'])} | {f(v['brier_base'])} | {f(v['brier_cold'])} | "
                             f"{f(v['brier_null'])} | {f(v['auc_bean'])} | {f(v['mean_sd_bean'])} |")
        (out / "RESULT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (out / "result.json").write_text(json.dumps({"criteria": crit, "per_seed": S}, indent=1, sort_keys=True) + "\n")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print("\n".join(lines[:9]))
        return
    for seed in map(int, a.seeds.split(",")):
        target = out / f"seed{seed}.json"
        if not target.exists():
            r = run_seed(seed, a.train, a.test)
            target.write_text(json.dumps(r, sort_keys=True) + "\n")
            print(seed, json.dumps(summarize(r)), flush=True)


if __name__ == "__main__":
    sys.exit(main())
