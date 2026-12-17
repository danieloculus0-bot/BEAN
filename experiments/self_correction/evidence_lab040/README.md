# Lab040 — learning while asking (pre-registered; fixes Lab039's D2 failure)

Criteria: [PREREGISTRATION_LAB040.md](../PREREGISTRATION_LAB040.md), committed (fa8d6c2) before the change was
implemented. Seeds 21–40 (never run). Values: `result.json` (keys D1–D4 correspond to E2, E1, E3, E4).

**Result: all criteria passed.**

| Criterion | Result |
|---|---|
| E1 wrong feedback, self-correction better (≥16/20) | **pass**: 20/20, +7.5345 true reward per trial; faulty checker identified in 20/20 seeds, its trust lowered to 0.423 on average |
| E2 drift (≥14/20, mean > 0) | **pass**: 18/20, +2.3013; switch latency median 5.0 vs 22.0 trials |
| E3 confound: checker of hard tasks never blamed (≥19/20) | **pass**: 20/20, reward difference -0.0063 |
| E4 stationary: no revisions (≥19/20) | **pass**: 20/20 |

**Shadow alone (reported, no threshold).** Plain arm, wrong-feedback trials 51–150: 0.032 per trial in Lab039
(no shadow, seeds 1–20) vs -1.425 with shadow (seeds 21–40). Different seeds, so only indicative.

**Reading.** Diagnosing a faulty source needs evidence gathered in the same situations; when BEAN retreats to
asking, grading its own shadow answer against the answer it receives keeps that evidence coming, at a cost of
one extra unit per question. With both pieces, it noticed the faulty checker, set its reports aside, trusted it
less and went back to the method that works. Synthetic bandit streams; a single faulty source that always
reports failure; same agent wrote and ran it.
