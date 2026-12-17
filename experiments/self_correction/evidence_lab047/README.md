# Lab047 — re-test of pattern-driven vigilance where changes can be witnessed (pre-registered)

Criteria: [PREREGISTRATION_LAB047.md](../PREREGISTRATION_LAB047.md), committed before the script change or any
run. Seeds 21–40. Script `lab046_patterns.py --own-methods`; values in `result.json`.

**Result: all criteria passed.**

| Criterion | Result |
|---|---|
| R1 change world: better reward in the 15 trials after each change, families 4–8 (≥15/20) | **pass**: 19/20, +1.8967 per trial |
| R2 stationary world: no harm (≥ −0.5) | **pass**: +0.0583 |
| R3 stationary world: no excess false changes (≤ none + 0.5) | **pass**: 0.2 vs 0.0 per seed |

The pattern formed in 20/20 change-world seeds (and 16/20
stationary-world seeds, from families 1–3). With it, BEAN checked right after surprising failures (about
17 extra checks per run) and accepted a change after 3 failures instead of 4.
In the stationary world those extra checks produced 0.2 false changes per seed on average
and no reward cost.

**Reading.** A pattern BEAN noticed about its own history (things it relies on tend to break) now changes how
vigilant it is, and it recovers faster after the next change without paying for it when nothing changes.
Lab046 failed to show this because its world kept BEAN from seeing repeated changes; this world gives each kind
of task its own tool. Synthetic; same agent; design chosen after Lab046 (precondition checked on seeds 97–99).
