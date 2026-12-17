# Lab046 — a learned pattern makes BEAN check for change sooner (pre-registered)

Criteria: [PREREGISTRATION_LAB046.md](../PREREGISTRATION_LAB046.md), committed (85df37c) before implementation.
Seeds 1–20. Values in `result.json`.

**Result: R1 failed; R2 and R3 passed trivially. The test did not exercise the mechanism.**

| Criterion | Result |
|---|---|
| R1 change world: better reward after changes, families 4–8 (≥15/20) | **fail**: 0/20, mean difference 0.0 |
| R2 stationary world: no harm | pass (0.0) |
| R3 stationary world: no extra false changes | pass (0.0 vs 0.0) |

The pattern ("concluded ≥ 3 times that the situation changed") was established in only
2/20 change-world seeds, so the two arms were almost always identical.
**Why:** after family 1's change, its failures entered BEAN's pooled experience of *fast* in those situations
(the revision only set aside family 1's *pre-change* outcomes). New families borrow that pooled experience, so
BEAN avoided *fast* in families 2 and 3 from the start, never saw them change, and never reached the 3
conclusions. That is reasonable behaviour, but it means this world cannot test the mechanism: the flaw is in the
experiment design, which assumed each family would be learned afresh. A fair test needs changes BEAN can
witness repeatedly (for example, different methods breaking in different families).
