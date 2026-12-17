# Lab040 pre-registration — learning while asking (fix for Lab039's D2 failure)

Committed before the change is implemented or run. Lab039 failed D2 because, after early faulty reports, asking
became the best choice and asking taught BEAN nothing. Change under test: when BEAN asks, it also runs *fast*
in shadow (cost 1 more, so asking costs 2) and the answer it receives grades that shadow answer
(`MethodSelector.record(..., shadow={"fast": label})`, label reported by the same source as any other outcome).

Same scenarios, payoffs and arms as Lab039 (`lab039_self_correction.py --shadow`), **seeds 21–40** (never run).

| ID | Criterion |
|---|---|
| E1 | wrong feedback: mean true reward on trials 51–150 higher with self-correction than without (both arms with shadow) in ≥ 16/20 seeds |
| E2 | drift: as D1 (≥ 14/20 seeds, mean > 0) |
| E3 | confound: no `distrust_source` in ≥ 19/20 seeds |
| E4 | stationary: no revision in ≥ 19/20 seeds |

Reported: whether shadow alone (plain arm) changes reward relative to Lab039's plain arm. Any failure is the result.
