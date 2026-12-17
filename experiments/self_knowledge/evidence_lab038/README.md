# Lab038 — pre-registered confirmation of Lab037 (seeds 11–20)

Criteria: [PREREGISTRATION_LAB038.md](../PREREGISTRATION_LAB038.md), committed (48efd18) before the run.
Values: `criteria.json` (computed from `seed*.json`); summary in `summary.json`.

| Criterion | Result |
|---|---|
| C1 pooled never-trained Brier online < frozen (≥8/10), mean online ≤ 0.25 | **pass**: 10/10, 0.151 (frozen 0.353) |
| C2 *periodic* online better (≥9/10) | **pass**: 10/10 |
| C3 question opened for *periodic* (≥8/10, median ≤ 10th task) | **pass**: 10/10, median 5th task |
| C4 cost on easy *fea* (mean Brier increase ≤ 0.03) | **pass**: +0.023 |

Replicated on a seed set chosen in advance and never looked at, by the same agent (not independent replication).
