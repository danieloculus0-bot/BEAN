# Lab043 — analogy that learns which description features matter (pre-registered)

Criteria: [PREREGISTRATION_LAB043.md](../PREREGISTRATION_LAB043.md), committed (3e66976) before implementation.
Seeds 21–40 (never run). Values in `result.json` (G1–G3 = H1–H3).

**Result: all criteria passed, at the threshold.**

| Criterion | Result |
|---|---|
| H1 first 5 trials, structural > outcome-only (≥16/20) | **pass**: 16/20, +1.9167 per trial |
| H2 first 10 trials, structural > none (≥16/20) | **pass**: 16/20, +1.9083 per trial (Lab041 without descriptions: 13/20) |
| H3 meaningless descriptions do no harm (≥ −0.5) | **pass**: +0.1917 |

Features judged relevant (out of 20 seeds): informative world — periodic 13, tight
10, vendor 4; null world — periodic 3, tight
3, vendor 1.

**Reading.** Weighing features by evidence lets BEAN use a description of a new kind of task before its first
outcome, and it now beats both no analogy and outcome-only analogy in most seeds. Weak points: both reward
criteria passed with no margin; with three features tested separately, a chance feature passed the test in
6/20 null worlds and the irrelevant `vendor` in
4/20 informative ones (no measurable harm in either). Synthetic; same agent.
