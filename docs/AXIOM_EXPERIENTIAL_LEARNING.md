# AXIOM experiential learning (QCDSM)

Applies [experience-based judgment](EXPERIENCE_BASED_JUDGMENT.md) to AXIOM's
operating environment: BEAN evaluates measured interventions, keeps what it
learned, including failures, and uses it to make later recommendations, which
people approve or reject in AXIOM.

## Modules

| Module | Role | Reuses |
| --- | --- | --- |
| `bean/learning/intervention_evaluation.py` | Deterministic verdict and economics for one trial: difference-in-differences against comparison departments, t-based 95% interval widened by placebo spread, baseline-trend, staffing and concurrent-change checks, ROI only for supported effects from estimator unit values | standard library only |
| `bean/learning/experiential_judgment.py` | Retains outcomes, recalls before recommending, pools failures with successes, limits transfer to matching contexts, records contradictions, challenges dependent adjustments | `speculative_hypotheses`, `speculative_evidence_links`, `speculative_reviews`, `ContradictionCourt` (new `outcome_conflict` type), `ChallengeGate` |
| `bean/learning/hypothesis_discovery.py` | Any reasoning adapter may propose unconventional interventions; output is validated and stored as `forbidden_for_action` hypotheses | `LLMAdapterBase`, speculation discipline |
| `bean/integration/axiom_experience.py` | Runs the loop against an AXIOM install: evidence → evaluation → memory → proposals (capacity adjustment, recommendation, rollback) | AXIOM `qcdsm_learning`, `learning_proposals` |

## What the cross-repo test demonstrates (`bean/tests/test_axiom_experiential_loop_cross_repo.py`)

Synthetic world, seeded, against a real AXIOM database:

1. A day-shift potluck is `supported`. Its ROI is computed from synthetic unit values, and a capacity adjustment is proposed. Capacity and lead time change only after a person approves it.
2. The same intervention on nights: `no_detectable_effect`, retained as a failure.
3. A raffle coincides with a site-wide seasonal drop. The naive change is −4.6 points; difference-in-differences gives no credit.
4. Two follow-up weeks: `insufficient_evidence`, and no forecast change.
5. A concurrent overtime cap in the same department: `confounded`.
6. An LLM-proposed office intervention (shared lunch → late engineering-change share) is tested like any other and `supported`.
7. Later decisions change because of retained experience. A new day department gets the potluck recommended, with the raffle rejected. A night department is not recommended the potluck. Frozen snapshots show BEAN would previously have said "no recommendation" and "pilot", respectively.
8. Held-out audit (`evaluate_transfer` + `audit_transfer`): the experienced policy beats the frozen, memoryless, random (grammar-matched) and rule-of-thumb (strong) baselines on unseen synthetic departments.
9. A second-year repeat finds no effect. BEAN records an outcome conflict, blocks its own earlier adjustment through the Challenge Gate, and proposes a rollback. A person rolls it back, capacity returns to baseline, and the original success stays on record.

## Honest limits

- Every number in the tests is synthetic, including the "true" effects used to generate data and score held-out decisions. Nothing here has been run on real operations or calibrated.
- The LLM discovery path runs in CI through a scripted test double. No live model was called, and the quality of real model proposals is untested.
- Weekly autocorrelation is not modeled. With few comparison departments, the placebo check is coarse; it widens the interval rather than acting as a separate test.
- Context transfer matches on shared context keys (for example `shift`). It does not learn which keys matter.
- Pooling uses a normal approximation (fixed-effect inverse-variance); between-trial heterogeneity is not modeled beyond the contradiction rule.
- Decisions are proposals. No scheduler, quoting engine or payroll system consumes them automatically.
