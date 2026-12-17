# Lab038 pre-registration — confirmation of Lab037 on fresh seeds

Committed before running. Script: `experiments/self_knowledge/lab037_online_humility.py` unchanged
(defaults: 100 training tasks per family, 40 test tasks per never-trained family, scoring after task 10).
Seeds: **11–20** (never run before). Output: `experiments/self_knowledge/evidence_lab038/`.

Hypothesis: recording outcomes during use corrects BEAN's overconfidence on never-trained task families,
and the contradiction surfaces as an open question.

| ID | Criterion (all must hold) |
|---|---|
| C1 | Pooled never-trained Brier: online < frozen in ≥ 8/10 seeds, and mean online ≤ 0.25 |
| C2 | *periodic*: online Brier < frozen in ≥ 9/10 seeds |
| C3 | *periodic*: an Uncertainty Garden question opens in ≥ 8/10 seeds, median ≤ 10th task of that family |
| C4 (cost, reported) | *fea* online Brier minus frozen ≤ 0.03 on the mean |

If C1–C3 hold the ledger may record the finding as replicated across independent seed sets by the same agent
(still not independent replication by another party). If any fails, the failure is reported as the result.
