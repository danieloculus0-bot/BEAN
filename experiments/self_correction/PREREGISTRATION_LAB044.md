# Lab044 pre-registration — generalising a lesson about a feedback source, and taking it back

Committed before implementation or any run. Change under test (`SelfKnowledge(..., generalize=True)`): once
BEAN has concluded that the same feedback source was wrong in **2 or more** task families, it sets that source's
reports aside in **every** family from then on (`distrust_source` with family `*`, a journal revision). The
generalisation is revisable per family: when, in the same situations, the source's reports and another source's
both show success (each ≥ 5 reports, 90% lower bound ≥ 0.5) in a family, BEAN records `trust_source` for that
family and counts that source's reports there again.

World. Four families run one after another, 100 trials each, situations alternate between two kinds. Methods,
payoffs and shadow grading while asking as Lab040 (*fast* truly 0.9, *careful* 0.95). Each report comes from
*honest* (60%) or *checker* (40%). In families 1–3 *checker* always reports failure. Family 4: **transfer
world** — *checker* still always reports failure; **null world** — *checker* reports the truth.
Both arms use self-correction (Lab040 setup); they differ only in `generalize`. Seeds 1–20.

| ID | Criterion |
|---|---|
| P1 | transfer world: true reward over family 4 trials 1–50 higher with generalisation in ≥ 16/20 seeds |
| P2 | null world: mean true reward difference (generalise − not) over family 4 ≥ −0.5 per trial |
| P3 | null world: the generalised distrust is lifted for family 4 (`trust_source`) in ≥ 15/20 seeds where it was generalised |

Any failure is the result. Synthetic; not a consciousness claim.
