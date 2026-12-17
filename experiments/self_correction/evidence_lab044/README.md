# Lab044 — generalising a lesson about a feedback source, and taking it back (pre-registered)

Criteria: [PREREGISTRATION_LAB044.md](../PREREGISTRATION_LAB044.md), committed (ffe1e8b) before implementation.
Seeds 1–20. Values in `result.json`.

**Result: all criteria passed.**

| Criterion | Result |
|---|---|
| P1 transfer: better true reward in family 4, trials 1–50 (≥16/20) | **pass**: 20/20, +1.89 per trial |
| P2 null (checker honest in family 4): no harm (≥ −0.5) | **pass**: +0.039 |
| P3 null: generalised distrust lifted for family 4 (≥75%) | **pass**: 20/20 |

The generalisation was made in 20/20 transfer-world seeds before family 4 (first at F2:19, F2:19, F2:24 …,
written family:trial). In the null world the checker's reports were set aside at first in family 4, and BEAN
started counting them again once they agreed with the honest source in the same situations.

**Reading.** A lesson about a person (this checker is wrong) now carries over to new kinds of task, which saves
BEAN re-discovering it each time, and it is retracted where it does not hold. Weak points: a single faulty
checker that is always wrong; the per-family lift needs about 5 agreeing reports per situation, so a faulty
source that is only sometimes wrong could be retracted too early. Synthetic; same agent.

**Disclosure.** A unit test assertion was wrong in the commit that started this run (it expected the
estimate to rise after the lift; the checker's earlier failures count again too). The test was corrected; the
mechanism was not changed.
