# Lab041 — analogical transfer between task families (pre-registered)

Criteria: [PREREGISTRATION.md](../PREREGISTRATION.md), committed (1f9fc03) before implementation. Seeds 1–20.
Mechanism: `MethodSelector(analogy=True)` (`analog()`), script `lab041_analogy.py`, values `result.json`.

**Result: F1 failed; F2 and F3 passed.**

| Criterion | Result |
|---|---|
| F1 reward over a new family's first 10 trials higher with analogy (≥16/20 seeds) | **fail**: 13/20, mean +0.4583 per trial |
| F2 analogy source has the same (hidden) archetype (≥80%) | **pass**: 84% of 1146 applications |
| F3 no harm in a world with no structure (≥ −0.5) | **pass**: -0.0375 |

**Where the gain is and is not** (first 10 trials, analogy − none, 40 new families per archetype):

| Archetype | mean difference | families better |
|---|---|---|
| treacherous (fast always fails) | +1.54 | 24/40 |
| brittle (fast fails on hard tasks) | +0.05 | 11/40 |
| robust (fast always works) | −0.21 | 10/40 |

BEAN recognises what a new kind of task is like (F2), typically from its 4th outcome, and in 30 of 120 new
families never confidently enough to use an analogy. The benefit is concentrated where pooled experience is most
misleading (*treacherous*). For *brittle* and *robust* families the pooled experience is already close, and early
outcomes on easy tasks cannot separate the two, so the analogy adds little or picks the wrong one of the pair.

**Disclosure.** The first evaluation crashed because analogy sources can be other new families already being
learned, not only training families; the archetype lookup was extended to both. Criteria unchanged.
