# Lab043 pre-registration — analogy that learns which description features matter

Committed before implementation or any run. Lab042 failed because neighbours were "most equal features", so an
irrelevant feature diluted them. Change under test: for each description feature, a leave-one-out test asks
whether "known families sharing this feature's value" predict each known family's outcomes better than pooled
experience (Bayes factor ≥ 3). Features that pass are **relevant**; a new family's structural neighbours are the
known families that match it on **all relevant features** (none relevant → no structural analogy). Outcome analogy
still takes over once it qualifies.

Same world, arms and script options as Lab042 (`lab042_structural_analogy.py --relevance`), **seeds 21–40**
(never run). Criteria unchanged:

| ID | Criterion |
|---|---|
| H1 | first 5 trials: structural > outcome-only in ≥ 16/20 seeds |
| H2 | first 10 trials: structural > none in ≥ 16/20 seeds |
| H3 | null descriptions: mean difference structural − outcome over first 10 trials ≥ −0.5 |

Also reported: which features were judged relevant (expected: periodic and tight, not vendor). Any failure is the result.
