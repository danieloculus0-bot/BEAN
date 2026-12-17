# Lab039 — does acting on its own diagnoses make BEAN decide better? (pre-registered)

Criteria: [PREREGISTRATION.md](../PREREGISTRATION.md), committed (cb87d90) before the code or any run.
20 seeds; per-seed streams in `seed*.json`; values in `result.json`.

**Result: not all criteria passed (D2 failed).**

| Criterion | Result |
|---|---|
| D1 drift: better true reward after the change (≥14/20, mean > 0) | **pass**: 20/20, +3.5531 per trial; switched away from the broken method after a median 5.0 trials vs 23.0 |
| D2 wrong feedback: better true reward on trials 51–150 (≥16/20) | **fail**: 13/20 (mean +2.6925) |
| D3 confound: never blames the checker of hard tasks (≥19/20) | **pass**: 20/20, reward unchanged |
| D4 stationary: no revisions (≥19/20) | **pass**: 20/20, reward unchanged |

**Why D2 failed.** Where the faulty checker reported a couple of early failures, BEAN, with payoffs +10/−20,
judged every method worse than asking for help, and asked on almost every remaining trial. Asking teaches it
nothing about the methods, so it never gathered the same-situation evidence needed to show the checker was
wrong. Where it kept trying long enough (13/20 seeds) it identified the faulty
checker, set its reports aside, lowered its trust (mean 0.455 from 0.5) and recovered.
The failure is in exploration under risk-averse payoffs, not in the diagnosis.

**Disclosure.** Before the main run, a seed-1 probe showed the mechanism never investigated beliefs that
looked fine *overall* (a method that worked, then broke; a source that disagreed with another). That was fixed
in the mechanism (commit after cb87d90, before the 20-seed run); the criteria were not changed. The same probe
showed the asking trap; it was left unchanged, so D2 is reported as failed.
