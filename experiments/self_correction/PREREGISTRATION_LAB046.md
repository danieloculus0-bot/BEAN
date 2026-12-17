# Lab046 pre-registration — a learned pattern ("situations change on me") makes BEAN check for change sooner

Committed before implementation or any run. Change under test (`SelfKnowledge(..., use_patterns=True)`): once
`self.patterns.situation_changed` is supported (concluded ≥ 3 times), (a) `expects_change()` is true, and the
caller syncs immediately after a surprising failure (predicted success ≥ 0.8, outcome failed) instead of only
every 5 trials; (b) the change test accepts 3 outcomes after the split instead of 4.

World. Eight families in sequence, 60 trials each, one feedback source, situations alternate between two kinds,
payoffs as Lab039. Families 1–3: *fast* succeeds with p 0.95 until a change trial drawn uniformly from 20–35,
then 0.05 (this establishes the pattern). Families 4–8: **change world** — same as 1–3; **stationary world** —
*fast* steady at 0.85, no change. *careful* 0.95 throughout. Both arms use self-correction; they differ only in
`use_patterns`. Seeds 1–20.

| ID | Criterion |
|---|---|
| R1 | change world: true reward over the 15 trials after each change, families 4–8 pooled, higher with patterns in ≥ 15/20 seeds |
| R2 | stationary world: mean true reward difference (patterns − none) over families 4–8 ≥ −0.5 per trial |
| R3 | stationary world: mean number of `forget_before` revisions in families 4–8 per seed, patterns arm ≤ none arm + 0.5 |

Any failure is the result.
