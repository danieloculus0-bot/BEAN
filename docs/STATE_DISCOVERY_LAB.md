# State discovery: BEAN finds, from its own receipts, the distinction a person used to add

**Status:** research only. Synthetic drawings through real EZ-FAIR extraction; synthetic outcomes. Six seeds;
receipts in [`experiments/state_discovery_2026-12-08/`](experiments/state_discovery_2026-12-08/). Ledger
`BEAN-LESSON-0011` (`causal_learning_demonstrated: false`).

Reproduce: `python -m bean.evaluation.state_discovery_lab --seed 31` with the ecosystem on `PYTHONPATH`
(about 9 minutes with a cold EZ-FAIR cache). Library: `bean/learning/state_refinement.py`.

## The gap this closes

In the [multi-tool workflow lab](MULTI_TOOL_WORKFLOW_LAB.md), BEAN could not tell an in-package standard that
answers a missing thread from cases that need a question. A person then added the state bit that separated
them, and BEAN learned on it. The lab recorded that: *it does not certify that BEAN discovered the distinction.*

## What BEAN now does when a lesson cannot separate cases

1. Flattens every receipt it produced while observing a task (here, the drawing review and the draft RFI) into
   `path=value` features. It knows nothing about drawings: only booleans, nulls and short categorical strings
   count; numbers, hashes and long text are ignored.
2. Keeps features that vary **within the family where the lesson failed**, with enough support, and merges
   features that split the tasks the same way (or exactly oppositely).
3. Trains one lesson space per candidate, plus "no refinement", on the same episodes, and picks the best on a
   selection set. Ties go to the simpler state.
4. Certifies only the winner, on **fresh** tasks, and only if all of the following hold:
   - it passes the existing transfer gate (probes, then a held-out audit against frozen, no-memory, random and
     safe-default controls);
   - its paired per-task advantage over the **best constant action** for the family has a one-sided 95% lower
     bound above zero;
   - it does no worse on the source family.

## The test

The family `info-standard-mixed` is built so that the obvious features don't work. Every note reads
`4X TAP THRU PER <standard>`:

- in half the tasks, the in-package standard states the thread, so proceeding is right;
- in a quarter, the standard is in the package but silent on the thread, so BEAN must ask;
- in a quarter, the standard isn't in the package, so BEAN must ask.

The base state (`review says information is missing`) is identical for every task.

Controls: a shuffled-outcome null (the same search with outcomes replaced by coin flips; nothing should
certify), and a randomly chosen candidate feature certified the same way.

## Results under the pre-registered rule

Seeds 7, 11 and 23 were development seeds. They shaped the rule, as described in the next section. Seeds 31, 47
and 59 were run once, after the rule was fixed.

| Seed | Real: chosen feature | Real: certified | Held-out reward: refined / best constant | Paired lower bound | Null: certified | Random candidate |
| --- | --- | --- | --- | --- | --- | --- |
| 7 (dev) | `rfi.items[].proposed_resolution.citations[].delegated=True` | **yes** | 8.19 / −6.25 | +10.82 | no | rejected |
| 11 (dev) | same | **yes** | 8.13 / −6.50 | +10.37 | no | rejected |
| 23 (dev) | same | **yes** | 8.19 / −6.25 | +10.82 | no | rejected |
| 31 | same | **yes** | 8.19 / −6.25 | +10.82 | no (chose no refinement) | inconclusive |
| 47 | same | **yes** | 8.06 / −5.75 | +9.58 | no | rejected |
| 59 | same | **yes** | 8.31 / −4.75 | +9.45 | no | accepted: the random pick happened to be the same feature |

On every seed BEAN picked, from 6–7 candidates, the feature that agrees 100% with the bit a person designed last
pass. That feature records that the cited document is the one the drawing itself references *and* states the
thread with a matching hole count.

The refinement also removed interference. Without it, experience in the new family pollutes the one shared
state, and the unrefined policy then fails on the *source* family on four seeds: −4.75 / −6.25 / −5.5 / −2.5
for seeds 7 / 23 / 31 / 59. The refined policy scores 8.19–8.5 there. On seeds 11 and 47 both score the same
(8.63, 8.38). There was no forgetting on any seed.

## How the rule got here (failures kept)

1. **Pooled candidates hid the answer** (`development_pooled_candidates_seed7.json`). Candidates were first drawn
   from source and target receipts together. The right feature appeared in 9 of 104 receipts, under the 10%
   support threshold, so it never entered the pool. BEAN chose a weaker feature that only partly separated the
   cases (29% agreement; held-out −0.75). The fix was to draw candidates from the target family's own receipts.
2. **The null control passed** (`development_first_criterion_seed7.json`). With coin-flip outcomes, a family-level
   feature let the policy learn "proceed here", which is genuinely cheaper on average than always asking. It
   beat every control in the transfer gate. Adding "must beat the best constant action" was not enough: on seed 7
   the null still won by 0.375. The paired lower-bound rule was then fixed, and judged only on new seeds 31/47/59.

## A finding about the existing transfer gate

On null seeds 7 and 59 the existing gate (`ExperienceCycle.transfer`) **accepted** a policy fitted to coin-flip
outcomes; only the new paired rule rejected it. In two-action spaces where the untrained default and the safe
default are the same action, the gate never compares against the *other* constant action. Earlier results this
affects: `information-sufficiency` acceptances in the multi-tool lab (`info-standard` v2 re-audit; plates and
flanges inside the volume workflow), where the accepted lesson behaves like "always proceed". Not changed yet:
adding a best-constant control to the gate is the next step, and those results should be re-run when it lands.

## Limits

- One lesson space and one constructed family; synthetic outcomes.
- The refinement adds one feature at a time; interactions between features are not searched.
- What a task exposes as receipts, the bucketing (0/1/2+), the support threshold and the confidence rule are
  human choices. BEAN chose the distinction; a person still chose where it looks.
- The normal approximation to the paired bound assumes at least 30 held-out tasks (enforced).
