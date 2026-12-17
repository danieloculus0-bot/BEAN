# Lab045 — a checker that is wrong only some of the time (pre-registered)

Criteria: [PREREGISTRATION_LAB045.md](../PREREGISTRATION_LAB045.md), committed before the script change or any
run. Seeds 1–20. Script `lab044_generalise.py --intermittent`; values in `result.json`.

**Result: both criteria passed.**

| Criterion | Result |
|---|---|
| Q1 no harm over 400 trials (≥ −0.5) | **pass**: +0.7717 per trial |
| Q2 full self-correction better (≥14/20) | **pass**: 15/20 |

The half-wrong checker was distrusted in some family in 15/20 seeds and everywhere in
8/20; a family-4 lift happened in 1/20 (the lift requires its reports
to look reliable, which a half-wrong checker's rarely do). In the remaining seeds BEAN did not gather enough
same-situation evidence to separate it from honest noise, and behaved like the plain arm.
Synthetic; same agent.
