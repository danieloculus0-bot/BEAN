# Lab039 pre-registration — does acting on its own diagnoses make BEAN decide better?

Committed before the script exists or any run. Seeds 1–20. Two arms per seed, identical task streams and
identical true outcomes (each outcome is drawn from a generator keyed by seed, scenario, trial and method, so it
does not depend on the arm): **corrected** (`SelfKnowledge(..., self_correct=True)` with a writable selector and
trust model, sync every 5 trials) and **plain** (same sync, no self-correction). Methods: *fast* (cost 1),
*careful* (cost 6), *ask* (expected utility 0). True reward: +10 correct, −20 wrong, minus cost; asking costs 1.

| Scenario | Stream |
|---|---|
| drift | 120 trials. *fast* succeeds with p 0.95 for trials 1–40, then 0.05. *careful* 0.95 throughout. One feedback source. |
| wrong feedback | 150 trials, context alternates between two kinds. Each outcome reported by *honest* (60%, true label) or *faulty* (40%, always "failed"). *fast* truly 0.9, *careful* 0.95. |
| confound (null) | 150 trials, context {hard: 0/1} at random. *senior* reports hard tasks, *junior* easy ones, both honest. *fast* truly 0.1 hard / 0.95 easy; *careful* 0.95. |
| stationary (null) | 120 trials, *fast* 0.9, *careful* 0.95, one source. |

| ID | Criterion |
|---|---|
| D1 | drift: mean true reward over trials 41–120 higher with correction in ≥ 14/20 seeds, mean difference > 0 |
| D2 | wrong feedback: mean true reward over trials 51–150 higher with correction in ≥ 16/20 seeds |
| D3 | confound: no `distrust_source` revision in ≥ 19/20 seeds |
| D4 | stationary: no revision of any kind in ≥ 19/20 seeds |

Also reported (no threshold): post-change switch latency, reward differences in the null scenarios, trust scores.
All four must hold for a positive result; any failure is the result. Synthetic; not a consciousness claim.
