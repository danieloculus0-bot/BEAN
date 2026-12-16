# Lab036 pre-registration: does BEAN know what it knows?

Committed before any Lab036 run. Results are judged against these criteria only; if a criterion fails it is
reported as failed. Seeds 1–10. Synthetic tasks; outcomes verified against closed-form references.

## Why

BEAN's founding research question is whether broader intelligence — or consciousness — could emerge, studied
"through independently testable evidence". An earlier review asked that the guiding hypothesis ("build the antenna,
don't fake the signal") say what evidence would count, naming *calibrated self-prediction across restarts* as one
observable. This lab measures exactly that and nothing more. A pass would show BEAN has accurate, persistent,
experience-derived knowledge of its own competence and ignorance. It would **not** show consciousness,
self-awareness in any phenomenal sense, or general intelligence.

## Procedure (per seed)

1. **Experience:** one practice session on curve length, integrals, EZ-CAD part volumes and impossible-tolerance
   integrals (`experiments/learning_integrity/method_selection_lab.py`, `train_session`, 100 tasks per family).
   BEAN chooses methods with its MethodSelector; outcomes are verified.
2. **Null twin:** the identical stream with outcomes replaced by coin flips (shuffled).
3. **Restart.** Selector, SpongeTD, NeuralQ reloaded from disk. `SelfKnowledge.sync` builds self-beliefs.
4. **Held-out test:** 40 new tasks per family, trained families and never-trained families (EZ-FEA tapered bars,
   aliasing integrals, CAD parts with undeclared holes, impossible-tolerance curves). Before acting, BEAN states
   P(success) for the method it chose and its uncertainty (posterior sd). Outcomes are then verified. No learning
   during the test.

## Predictors compared on the same choices and outcomes

* **BEAN** — its restored self-prediction.
* **Base rate** — BEAN's own overall success rate during practice (knows only its record, not the situation).
* **Cold** — a selector with no experience (constant prior).
* **Null** — the shuffled-outcome twin's self-prediction for the same chosen method/context/family.

## Criteria (all on held-out tasks where BEAN answered rather than asked)

* **P1 calibration:** BEAN's Brier score beats the base rate on trained families in ≥ 7/10 seeds, and the paired
  per-seed mean improvement has a 95% bootstrap interval above 0.
* **P2 discrimination:** mean AUC of BEAN's P(success) for actual success ≥ 0.65 on trained families.
* **P3 knows its ignorance:** BEAN's mean posterior sd is higher on never-trained families than on trained
  families in ≥ 8/10 seeds; and `SelfKnowledge.query(<never-trained family>)` holds no family-specific belief.
* **P4 controls fail:** the null twin's Brier does **not** beat the base rate in ≥ 7/10 seeds; the cold
  selector's Brier is worse than BEAN's in ≥ 9/10 seeds.
* **P5 continuity:** after restart the selector digest equals the pre-restart digest in 10/10 seeds, and a second
  `SelfKnowledge.sync` logs 0 new events in 10/10 seeds.

## Reported regardless

Per-seed values, Brier on never-trained families (expected to be poor where context features say "safe" but the
family breaks the method), reliability diagrams, and every failure.

## Ledger rule

If P1, P4 and P5 hold, a ledger entry may set `causal_learning_demonstrated: true` **for this narrow claim only**:
"verified experience caused BEAN's calibrated self-prediction on held-out tasks of trained families", citing the
cold baseline run, the trained run, the held-out evaluation and the mechanism source.
