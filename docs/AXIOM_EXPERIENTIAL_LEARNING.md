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

## Universal module contract (all AXIOM modules)

The same loop now covers every module that commits to a number. AXIOM records each committed number as a prediction and closes it with the actual outcome (`superforge/modules/learning_contract.py`). BEAN evaluates the predicted-vs-actual record per segment and retains the result in the same experience ledger. There is no second engine.

| Addition | Module | Reuses |
| --- | --- | --- |
| Is a module's standard consistently off? | `intervention_evaluation.evaluate_calibration` (log-ratio or difference, t-interval, `since` window so old evidence is not counted twice) | stdlib |
| Calibration memory and contradiction | `ExperienceLedger.record_calibration` / `calibration_history` | hypothesis store, evidence links, Contradiction Court |
| Propose, reinforce, challenge, roll back; never re-propose evidence a person declined | `AxiomExperienceLoop.evaluate_calibration_segment` | AXIOM `learning_proposals`, Challenge Gate |
| Morale-first cross-domain investigation | `cross_domain.investigate`, `AxiomExperienceLoop.investigate_department` | AXIOM department metrics |

**Walkthrough** (`bean/tests/test_axiom_universal_walkthrough_cross_repo.py`, pinned AXIOM, EZ-CAM and EZstimate commits). One synthetic job, part and drawing checksum goes through these steps:

1. Drawing and RFQ.
2. EZ CAM plan.
3. EZ Methods per-operation adoption.
4. EZstimate estimate, consistent with AXIOM's baseline run cost.
5. Morale- and capacity-aware quote, with recent absence pricing a capacity shortfall once, as overtime.
6. Capacity-aware schedule.
7. Production events.
8. Final inspection and NCR.
9. Actual profitability, with variance counted once per line.
10. BEAN evaluation.

**What BEAN does with it:**
- It finds setups ran 1.5× the standard over four operations. A person approves after reading the plain explanation, and the repeat order's quote applies it: the profit miss falls from $188 to $27.
- One observation per process is reported as insufficient, so it changes nothing.
- Lateness is traced, Morale first, to overtime through absence, labeled as association. The job's loss is attributed once.
- In year two, setups match the standard. BEAN blocks its own calibration and proposes a rollback; after a person rolls it back, the next quote returns to the standard.
- A rejected finding is not re-proposed from the same evidence.

**Honest limits, in addition to those above:**
- The walkthrough calls module functions. It doesn't start from the AXIOM UI or import a PDF package.
- Recut and rework from an NCR is not implemented.
- BEAN Core runs in the same process as AXIOM in the tests. Packaging it with AXIOM (installer, health checks, restart recovery, unavailable-Core behavior) is not done. See AXIOM `docs/LEARNING_COVERAGE.md`.
