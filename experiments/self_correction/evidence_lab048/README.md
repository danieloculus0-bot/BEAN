# Lab048 — vigilance that fades when changes stop (pre-registered)

Criteria: [PREREGISTRATION_LAB048.md](../PREREGISTRATION_LAB048.md), committed (0c5e057) before implementation.
Seeds 41–60 (never run). Script `lab048_fading.py`; values in `result.json`.

**Result: all criteria passed.**

| Criterion | Result |
|---|---|
| S1 settled world: fading arm no longer vigilant at the end (≥18/20) | **pass**: 20/20 (persistent: 8/20, only where its pattern never formed) |
| S2 change world: still vigilant (≥18/20) and better after changes than no patterns (≥15/20) | **pass**: vigilant 19/20, better 20/20, +1.6778 per trial |
| S3 settled world: fewer surprise checks in families 9–12 | **pass**: 0.35 vs 7.8 per run |

Settled-world reward over families 4–12 was the same in all arms (none 2.9991, persistent 2.9949,
fading 3.0009): staying vigilant after changes stopped cost little in this world. The fix matters for
what BEAN believes and how much checking it does, not for reward here.

**Reading.** BEAN now notices when the kinds of task it works on have been stable, and its watchfulness tracks how
often things have *recently* changed: it relaxes when changes stop and stays alert while they keep happening.
Synthetic; same agent. The window (last 6 experiences, at least 2 changes) is a design choice, not learned.
