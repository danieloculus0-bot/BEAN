# Lab047 pre-registration — re-test of Lab046 in a world where changes can be witnessed

Committed before the script change or any run. Lab046 could not test `use_patterns` because pooled experience
kept BEAN away from a method once it had broken in one family. Design change only: **each family has its own
quick method** (`fast_F1`, `fast_F2`, …; cost 1), so one tool breaking says nothing about another, while
*careful* (cost 6, 0.95) is shared. Asking costs 1. Everything else as Lab046 (8 families × 60 trials, change
trial uniform in 20–35, families 1–3 always change; families 4–8 change in the **change world** and stay at 0.85
in the **stationary world**; both arms self-correct; they differ only in `use_patterns`).
A precondition check on design seeds 97–99 (not used here) confirmed the pattern forms in this world; outcomes
were not compared. Seeds **21–40**.

Criteria unchanged from Lab046:

| ID | Criterion |
|---|---|
| R1 | change world: true reward over the 15 trials after each change, families 4–8 pooled, higher with patterns in ≥ 15/20 seeds |
| R2 | stationary world: mean true reward difference (patterns − none) over families 4–8 ≥ −0.5 per trial |
| R3 | stationary world: mean `forget_before` revisions in families 4–8 per seed, patterns ≤ none + 0.5 |

Any failure is the result.
