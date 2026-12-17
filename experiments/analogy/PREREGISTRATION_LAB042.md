# Lab042 pre-registration — analogy from task descriptions, before any outcome

Committed before implementation or any run. Lab041 failed F1: outcome-based analogy needs outcomes (typically 4)
before it can recognise a new kind of task. Change under test: families carry a **description** visible before
any outcome (`MethodSelector.describe(family, features)`, a journal entry). With `analogy=True`, a new family with
too few outcomes for outcome analogy takes as its prior the pooled experience of the known families whose
descriptions match it best (most equal features) — **only if** descriptions have proven predictive: leave-one-out
over known families, the description neighbours' rates must predict each family's outcomes better than pooled
rates by a total Bayes factor ≥ 3. Outcome analogy takes over once it qualifies.

World as Lab041 (same archetypes, situations, payoffs), except: **12** training families (4 per archetype),
6 test families (2 per archetype), 60 training trials per family, 20 test trials. Each family has 3 binary
description features: `periodic` and `tight` determine the archetype (robust 0/0, brittle 0/1, treacherous 1/any),
each reported correctly with probability 0.9; `vendor` is random. **Null:** all three features random.
Arms (same training journal and true outcomes): **none**, **outcome** (Lab041 analogy, descriptions ignored),
**structural** (descriptions + outcome analogy). Seeds 1–20.

| ID | Criterion |
|---|---|
| G1 | reward over each new family's first 5 trials: structural > outcome in ≥ 16/20 seeds |
| G2 | reward over first 10 trials: structural > none in ≥ 16/20 seeds (Lab041's failed criterion) |
| G3 | null descriptions: mean reward difference structural − outcome over first 10 trials ≥ −0.5 per trial |

Also reported: share of null seeds in which descriptions were judged predictive. Any failure is the result.
