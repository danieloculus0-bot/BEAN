"""Rebuild the Lab030/Lab031 scoreboard from raw evidence files.

Every number in SCOREBOARD.md is computed here from the per-run JSON written
by the experiments; nothing is typed by hand. Re-run after any new evidence.
"""
from __future__ import annotations

import glob
import hashlib
import json
import random
import statistics
from pathlib import Path

ROOT = Path(__file__).parent / "evidence"


def boot(diffs, seed=1729):
    rng = random.Random(seed)
    means = sorted(statistics.mean(diffs[rng.randrange(len(diffs))] for _ in diffs)
                   for _ in range(2000))
    return round(statistics.mean(diffs), 4), [round(means[50], 4), round(means[1950], 4)]


def lab030():
    runs = {}
    for f in sorted(glob.glob(str(ROOT / "lab030" / "run-*.json"))):
        r = json.load(open(f))
        runs[(r["regime"], r["arm"], r["run_seed"])] = r
    if not runs:
        return None, []
    rows, lines = {}, []
    for regime in ("engineered", "rich"):
        for arm in ("cold", "tabular", "neural"):
            sel = [r for k, r in runs.items() if k[0] == regime and k[1] == arm]
            for mode in ("plain", "intuition"):
                if not sel:
                    continue
                rows[(regime, arm, mode)] = {
                    "seeds": [r["run_seed"] for r in sel],
                    "solved": [r["holdout"][mode]["solved"] for r in sel],
                    "count": sel[0]["holdout"][mode]["count"],
                    "mean_steps": [r["holdout"][mode]["mean_steps"] for r in sel]}
    paired = {}
    for regime in ("engineered", "rich"):
        for mode in ("plain", "intuition"):
            diffs = []
            for s in (1, 2, 3):
                t, n = runs.get((regime, "tabular", s)), runs.get((regime, "neural", s))
                if not (t and n):
                    continue
                for a, b in zip(t["holdout_rows"][mode], n["holdout_rows"][mode]):
                    assert a["seed"] == b["seed"]
                    diffs.append(a["steps"] - b["steps"])  # positive: neural shorter
            if diffs:
                m, ci = boot(diffs)
                paired[(regime, mode)] = {"pairs": len(diffs), "mean_steps_saved_by_neural": m,
                                          "bootstrap_95pct_ci": ci}
    lines.append("## Lab030 - maze generalization (frozen holdout, 240 maps x 3 seeds)\n")
    lines.append("| Regime | Arm | Controller | Solved per seed | Mean moves per seed | Mean |")
    lines.append("|---|---|---|---|---|---:|")
    for (regime, arm, mode), v in rows.items():
        lines.append(f"| {regime} | {arm} | {mode} | {', '.join(f'{x}/{v['count']}' for x in v['solved'])}"
                     f" | {', '.join(f'{x:.1f}' for x in v['mean_steps'])} | {statistics.mean(v['mean_steps']):.1f} |")
    lines.append("\nPaired per-map comparison (tabular moves minus neural moves; positive = neural shorter):\n")
    lines.append("| Regime | Controller | Pairs | Mean moves saved by neural | 95% bootstrap CI |")
    lines.append("|---|---|---:|---:|---|")
    for (regime, mode), v in paired.items():
        lines.append(f"| {regime} | {mode} | {v['pairs']} | {v['mean_steps_saved_by_neural']:+.2f} | {v['bootstrap_95pct_ci']} |")
    sizes = {k: r["model_size"] for k, r in runs.items() if k[2] == 1 and k[1] != "cold"}
    lines.append("\nModel size after training (seed 1): " + "; ".join(
        f"{k[0]}/{k[1]}: {json.dumps(v, sort_keys=True)}" for k, v in sorted(sizes.items())))
    secs = {f"{k[0]}/{k[1]}": statistics.mean(r["train_seconds"] for kk, r in runs.items()
                                              if kk[:2] == k[:2]) for k in runs if k[1] != "cold"}
    lines.append("\nMean training seconds per run: " + "; ".join(
        f"{k}: {v:.1f}" for k, v in sorted(secs.items())))
    return {"rows": {"|".join(k): v for k, v in rows.items()},
            "paired": {"|".join(k): v for k, v in paired.items()}}, lines


def lab031():
    rec = [json.load(open(f)) for f in sorted(glob.glob(str(ROOT / "lab031" / "recall-seed*.json")))]
    con = [json.load(open(f)) for f in sorted(glob.glob(str(ROOT / "lab031" / "continual-seed*.json")))]
    if not rec:
        return None, []
    lines = ["\n## Lab031 - learned recall vs production lexical recall (full store)\n"]
    lines.append(f"{rec[0]['memories']} synthetic memories, {rec[0]['train_people']} training people, "
                 f"{rec[0]['test_people']} never-seen test people, {rec[0]['feedback_events']} feedback events per seed.\n")
    lines.append("| Seed | Condition | Lexical hit@1 | Non-learned IDF hit@1 | Learned hit@1 | Lexical recall@6 | Learned recall@6 | Paired gain (95% CI) | Sleep gate decision |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---|---|")
    summary = {}
    for r in rec:
        for cond, key in (("new people", "new_people"), ("unseen word pairs", "unseen_pairs")):
            res = r["results"]
            p = r[f"paired_{key}"]
            lines.append(
                f"| {r['seed']} | {cond} | {res['lexical_' + key]['hit_at_1']:.3f} | "
                f"{res['idf_unlearned_' + key]['hit_at_1']:.3f} | {res['learned_' + key]['hit_at_1']:.3f} | "
                f"{res['lexical_' + key]['recall_at_6']:.3f} | {res['learned_' + key]['recall_at_6']:.3f} | "
                f"{p['mean_hit_at_1_gain']:+.3f} {[round(x, 3) for x in p['paired_bootstrap_95pct_ci']]} | "
                f"{r['sleep_consolidation']['decision']} |")
            summary.setdefault(key, []).append(res["learned_" + key]["hit_at_1"] - res["lexical_" + key]["hit_at_1"])
    lines.append("\nInternal sleep-gate holdout (ranking within the lists BEAN showed) vs the independent full-store test:\n")
    lines.append("| Seed | Gate incumbent hit@1 | Gate candidate hit@1 | Full-store hit@1 before sleep (awake model) | Full-store hit@1 after sleep (promoted/served) | Restart bit-identical |")
    lines.append("|---|---:|---:|---:|---:|---|")
    for r in rec:
        s = r["sleep_consolidation"]
        before = r["results"].get("working_before_sleep_new_people", {}).get("hit_at_1")
        lines.append(f"| {r['seed']} | {s['incumbent_eval']['hit_at_1']:.3f} | {s['candidate_eval']['hit_at_1']:.3f} | "
                     f"{'n/a' if before is None else f'{before:.3f}'} | "
                     f"{r['results']['learned_new_people']['hit_at_1']:.3f} | {r['restart_identical']} |")
    lines.append("\nLearning curve (provisional working model, first 120 new-people questions):\n")
    lines.append("| Seed | " + " | ".join(str(c["feedback_events"]) for c in rec[0]["curve"]) + " |")
    lines.append("|---|" + "---:|" * len(rec[0]["curve"]))
    for r in rec:
        lines.append(f"| {r['seed']} | " + " | ".join(f"{c['working_new_people']['hit_at_1']:.3f}" for c in r["curve"]) + " |")
    if con:
        lines.append("\n### Continual learning: topic set A, then topic set B (hit@1, new people)\n")
        lines.append("| Seed | Lexical A | A after A | A after B, online only | A after B, sleep replay | Lexical B | B after B, online only | B after B, sleep replay |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for c in con:
            lines.append(f"| {c['seed']} | {c['lexical_A']['hit_at_1']:.3f} | {c['A_after_learning_A']['hit_at_1']:.3f} | "
                         f"{c['A_after_B_online_no_replay']['hit_at_1']:.3f} | {c['A_after_B_sleep_replay']['hit_at_1']:.3f} | "
                         f"{c['lexical_B']['hit_at_1']:.3f} | {c['B_after_B_online_no_replay']['hit_at_1']:.3f} | "
                         f"{c['B_after_B_sleep_replay']['hit_at_1']:.3f} |")
    old = [json.load(open(f)) for f in sorted(glob.glob(
        str(ROOT / "lab031_run1_sleep_restarted_from_checkpoint" / "recall-seed*.json")))]
    if old:
        lines.append("\n### Superseded run 1 (sleep restarted from the last checkpoint, discarding awake learning)\n")
        lines.append("| Seed | Lexical hit@1 | Served learned hit@1 | Decision |")
        lines.append("|---|---:|---:|---|")
        for r in old:
            lines.append(f"| {r['seed']} | {r['results']['lexical_new_people']['hit_at_1']:.3f} | "
                         f"{r['results']['learned_new_people']['hit_at_1']:.3f} | {r['sleep_consolidation']['decision']} |")
    return {"mean_hit_at_1_gain": {k: statistics.mean(v) for k, v in summary.items()},
            "mean_learned_hit_at_1_new_people": statistics.mean(
                r["results"]["learned_new_people"]["hit_at_1"] for r in rec),
            "mean_lexical_hit_at_1_new_people": statistics.mean(
                r["results"]["lexical_new_people"]["hit_at_1"] for r in rec)}, lines


def main():
    a, la = lab030()
    b, lb = lab031()
    files = sorted(glob.glob(str(ROOT / "**" / "*.json"), recursive=True))
    manifest = {Path(f).relative_to(ROOT).as_posix(): hashlib.sha256(Path(f).read_bytes()).hexdigest()
                for f in files if not f.endswith("scoreboard.json")}
    head = ["# BEAN neural learning scoreboard (Lab030 / Lab031)\n",
            "Generated by `experiments/neural_learning/scoreboard.py` from the raw JSON in this folder. "
            "All environments and memories are synthetic. Host labels/rewards are not independently verified.\n"]
    (ROOT / "SCOREBOARD.md").write_text("\n".join(head + la + lb) + "\n", encoding="utf-8")
    (ROOT / "scoreboard.json").write_text(json.dumps(
        {"lab030": a, "lab031": b, "evidence_sha256": manifest}, indent=1, sort_keys=True) + "\n")
    print("\n".join(la + lb))


if __name__ == "__main__":
    main()
