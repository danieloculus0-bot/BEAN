"""Rebuild the Lab032-035 scoreboard from raw evidence (nothing typed by hand).

Reports per-seed values and between-seed variation, not only pooled means.
"""
from __future__ import annotations

import glob
import hashlib
import sys
import json
import statistics as st
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOTS = {"lab032": HERE.parent / "neural_learning" / "evidence" / "lab032",
         "lab032_heldout_dev": HERE.parent / "neural_learning" / "evidence" / "lab032_heldout_dev",
         "lab033": HERE / "evidence" / "lab033", "lab035": HERE / "evidence" / "lab035"}
LAB034 = HERE / "evidence" / "lab034_transfer_gate_nulls.json"


def load(name):
    return [json.load(open(f)) for f in sorted(glob.glob(str(ROOTS[name] / "seed*.json")))]


def ms(values):
    values = list(values)
    if not values:
        return "n/a"
    if len(values) == 1:
        return f"{values[0]:.3f}"
    return f"{st.mean(values):.3f} ± {st.stdev(values):.3f} [{min(values):.3f}, {max(values):.3f}]"


def lab032(name):
    runs = load(name)
    if not runs:
        return []
    strategies = list(runs[0]["strategies"])
    tests = list(runs[0]["lexical"])
    lines = [f"\n## {name} — replay strategies ({len(runs)} seeds; dev people: {runs[0].get('dev_people', 'train')}; "
             f"{runs[0]['events_per_phase']} events/phase; {runs[0]['label_noise']:.0%} wrong labels)\n",
             "Full-store hit@1 on never-seen people, mean ± sd [min, max] across seeds.\n",
             "| Strategy | " + " | ".join(tests) + " | after phase A, retention_A |",
             "|---|" + "---|" * (len(tests) + 1)]
    lines.append("| production lexical | " + " | ".join(ms(r["lexical"][t]["hit_at_1"] for r in runs) for t in tests)
                 + " | |")
    for s in strategies:
        lines.append(f"| {s} | " + " | ".join(ms(r["strategies"][s]["final"][t]["hit_at_1"] for r in runs)
                                             for t in tests)
                     + f" | {ms(r['strategies'][s]['after_A_retention_hit_at_1'] for r in runs)} |")
    lines.append("\nPaired per-seed difference vs awake-only (acquisition_B + retention_A, summed):\n")
    lines.append("| Strategy | per-seed difference | seeds better |")
    lines.append("|---|---|---:|")
    for s in [x for x in strategies if x != "awake"]:
        d = [r["strategies"][s]["final"]["acquisition_B"]["hit_at_1"] + r["strategies"][s]["final"]["retention_A"]["hit_at_1"]
             - r["strategies"]["awake"]["final"]["acquisition_B"]["hit_at_1"]
             - r["strategies"]["awake"]["final"]["retention_A"]["hit_at_1"] for r in runs]
        lines.append(f"| {s} | {', '.join(f'{x:+.2f}' for x in d)} | {sum(x > 1e-9 for x in d)}/{len(d)} |")
    return lines


def lab033():
    runs = load("lab033")
    if not runs:
        return []
    fams = list(runs[0]["evaluation"]["results"])
    arms = ["selector", "best_fixed_on_dev", "oracle", "cold_selector", "null_selector", "coarse", "fine",
            "richardson", "tabular_lesson", "neural_lesson", "ask"]
    tools = {k: v["tools"] for k, v in runs[0]["tools"].items() if v["status"] == "integrated"}
    lines = [f"\n## Lab033 — method selection across tools and domains ({len(runs)} seeds)\n",
             f"Callable portfolio tools: {json.dumps(tools)}. Mean reward per task (correct +10, wrong −20, minus "
             "cost); rows are unseen tasks of trained families, then never-trained transfer families.\n",
             "| Family | group | " + " | ".join(arms) + " | selector > best fixed (seeds) |",
             "|---|---|" + "---:|" * len(arms) + "---|"]
    for f in fams:
        g = runs[0]["evaluation"]["results"][f]["group"]
        vals = {a: [r["evaluation"]["results"][f]["mean_reward"][a] for r in runs] for a in arms}
        wins = sum(a > b for a, b in zip(vals["selector"], vals["best_fixed_on_dev"]))
        ties = sum(a == b for a, b in zip(vals["selector"], vals["best_fixed_on_dev"]))
        lines.append(f"| {f} | {g} | " + " | ".join(f"{st.mean(v):.2f}" for v in vals.values())
                     + f" | {wins}/{len(runs)} (ties {ties}) |")
    lines.append("\nSelector minus best-fixed-on-dev, per seed:\n")
    for f in fams:
        d = [r["evaluation"]["results"][f]["mean_reward"]["selector"] - r["evaluation"]["results"][f]["mean_reward"]["best_fixed_on_dev"] for r in runs]
        lines.append(f"- {f}: {', '.join(f'{x:+.2f}' for x in d)} (sd {st.stdev(d):.2f})")
    lines.append("\nOnline revision inside transfer families (selector keeps learning; first half → second half):\n")
    lines.append("| Family | first half | second half | seeds improved | conflicts filed (per seed) |")
    lines.append("|---|---:|---:|---:|---|")
    for f in runs[0]["evaluation"]["online_revision"]:
        a = [r["evaluation"]["online_revision"][f]["first_half"] for r in runs]
        b = [r["evaluation"]["online_revision"][f]["second_half"] for r in runs]
        c = [r["evaluation"]["online_revision"][f]["conflicts_filed"] for r in runs]
        lines.append(f"| {f} | {st.mean(a):.2f} | {st.mean(b):.2f} | {sum(y > x for x, y in zip(a, b))}/{len(runs)} | {c} |")
    restored = all(all(r["evaluation"]["restored_exactly"].values()) for r in runs)
    choices = {}
    for r in runs:
        for m, n in r["evaluation"]["results"]["spatial"]["selector_choices"].items():
            choices[m] = choices.get(m, 0) + n
    lines.append(f"\nRestart restored selector, SpongeTD and NeuralQ digests exactly in every seed: **{restored}**. "
                 f"Best fixed method on dev, per seed: {[r['evaluation']['best_fixed_on_dev'] for r in runs]}. "
                 f"Selector choices on unseen spatial tasks (all seeds): {choices}.")
    return lines


def lab034():
    if not LAB034.exists():
        return []
    d = json.load(open(LAB034))
    lines = [f"\n## Lab034 — transfer-gate false certifications ({d['seeds']} seeds, identical policies)\n",
             "| Target family | legacy accepted | strict accepted | legacy rejected | strict rejected | inconclusive (legacy/strict) |",
             "|---|---:|---:|---:|---:|---|"]
    for f, v in d["summary"].items():
        lines.append(f"| {f} | {v['legacy']['accepted']} | {v['strict']['accepted']} | {v['legacy']['rejected']} | "
                     f"{v['strict']['rejected']} | {v['legacy']['inconclusive']}/{v['strict']['inconclusive']} |")
    return lines


def lab035():
    runs = load("lab035")
    if not runs:
        return []
    lines = [f"\n## Lab035 — longitudinal growth, six restarted sessions ({len(runs)} seeds)\n",
             "Held-out selector reward per family after each session (mean across seeds; best fixed method and "
             "oracle in brackets; the best fixed method is chosen IN HINDSIGHT on the same test tasks, an optimistic baseline). Zero-shot = before any practice on that family.\n"]
    fams = list(runs[0]["sessions"][-1]["held_out"])
    lines.append("| Session | " + " | ".join(fams) + " | regressions (seeds) | practice reward |")
    lines.append("|---|" + "---|" * (len(fams) + 2))
    for i in range(len(runs[0]["sessions"])):
        cells = []
        for f in fams:
            vals = [r["sessions"][i]["held_out"].get(f) for r in runs]
            if vals[0] is None:
                cells.append("")
            else:
                cells.append(f"{st.mean(v['selector'] for v in vals):.2f} "
                             f"({st.mean(v['best_fixed'] for v in vals):.2f}/{st.mean(v['oracle'] for v in vals):.2f})")
        regs = [r["sessions"][i]["regressions"] for r in runs]
        cad = runs[0]["sessions"][i]["cad_available"]
        lines.append(f"| S{i + 1}{'' if cad else ' (no EZ-CAD)'} | " + " | ".join(cells)
                     + f" | {regs} | {ms(r['sessions'][i]['practice']['mean_reward'] for r in runs)} |")
    lines.append("\nZero-shot (before practice) vs after the session's practice, new families:\n")
    for i in range(len(runs[0]["sessions"])):
        z = runs[0]["sessions"][i].get("zero_shot")
        if not z:
            continue
        for f in z:
            before = [r["sessions"][i]["zero_shot"][f]["selector"] for r in runs]
            after = [r["sessions"][i]["held_out"][f]["selector"] for r in runs]
            lines.append(f"- S{i + 1} {f}: zero-shot {ms(before)} → after practice {ms(after)}")
    lines.append("\nBEAN's own curriculum (practice allocation chosen from its scoreboard), seed "
                 f"{runs[0]['seed']}: " + "; ".join(f"S{i + 1} {s['curriculum']['allocation']}"
                                                   for i, s in enumerate(runs[0]["sessions"])))
    return lines


def main():
    head = ["# BEAN learning-integrity scoreboard (Lab032–Lab035)\n",
            "Generated by `experiments/learning_integrity/scoreboard.py` from raw per-seed JSON. Synthetic tasks; "
            "host-attested outcomes checked against independent closed-form references.\n"]
    body = lab034() + lab032("lab032") + lab032("lab032_heldout_dev") + lab033() + lab035()
    files = sorted(p for root in list(ROOTS.values()) + [LAB034.parent] for p in Path(root).glob("*.json"))
    manifest = {str(p.relative_to(HERE.parent)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    out = HERE / "evidence"
    out.mkdir(parents=True, exist_ok=True)
    (out / "SCOREBOARD.md").write_text("\n".join(head + body) + "\n", encoding="utf-8")
    (out / "evidence_manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    # Windows consoles may use a legacy code page; never fail on printing a minus sign.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n".join(body))


if __name__ == "__main__":
    main()
