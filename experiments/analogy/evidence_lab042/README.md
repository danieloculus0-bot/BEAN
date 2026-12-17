# Lab042 — analogy from task descriptions (pre-registered)

Criteria: [PREREGISTRATION_LAB042.md](../PREREGISTRATION_LAB042.md), committed (e96ce71) before implementation.
Seeds 1–20. Values in `result.json`.

**Result: G1 and G2 failed; G3 passed.**

| Criterion | Result |
|---|---|
| G1 first 5 trials, structural > outcome-only (≥16/20) | **fail**: 8/20, mean +0.55 |
| G2 first 10 trials, structural > none (≥16/20) | **fail**: 15/20, mean +1.1542 |
| G3 meaningless descriptions do no harm (≥ −0.5) | **pass**: 0.0042 |

Descriptions were judged predictive in 6/20 informative worlds and
0/20 null worlds: BEAN was never fooled, but usually too cautious to
use descriptions that did carry information. **Why:** neighbours were "the families with the most equal
features", so a random `vendor` feature decided neighbourhoods as much as the two features that matter. A seed-1
probe showed this before the run; the mechanism was left as pre-registered.
