# Lab041 pre-registration — analogical transfer between task families

Committed before implementation or any run. Question: when BEAN meets a new kind of task, can it recognise from a
few outcomes that it behaves like a kind it already knows, and borrow that kind's experience?

Mechanism under test (to be implemented): `MethodSelector(..., analogy=True)`. For a family with at least 2
recorded outcomes, compare the likelihood of those outcomes under each known family's per-(method, situation)
success rates against the pooled rates; if the best family wins by a Bayes factor ≥ 3, that family's experience
replaces the pooled experience as the new family's prior. Every use is explainable (source family and factor).

World. Situations {hard: 0/1}; methods *fast* (cost 1), *careful* (cost 6), *ask* (utility 0); +10 / −20.
Archetypes (true success p): **brittle** fast 0.95 easy / 0.10 hard, careful 0.95; **robust** fast 0.95 / 0.95,
careful 0.95; **treacherous** fast 0.10 / 0.10, careful 0.90. Training: 6 families (2 per archetype), 60 trials
each, interleaved. Test: 6 new families (2 per archetype), 20 trials each, online. The archetype is never given
to BEAN. Arms share the training journal and true outcomes; differ only in `analogy`. Seeds 1–20.
Null world: every family robust.

| ID | Criterion |
|---|---|
| F1 | true reward over each new family's first 10 trials higher with analogy in ≥ 16/20 seeds |
| F2 | when analogy is applied, its source family has the new family's archetype in ≥ 80% of applications (pooled) |
| F3 | null world: mean reward difference (analogy − none) over the first 10 trials ≥ −0.5 per trial |

Any failure is the result. Synthetic; not a consciousness claim.
