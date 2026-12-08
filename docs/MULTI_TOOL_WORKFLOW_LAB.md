# Multi-tool workflow lab: does experience change behavior on unfamiliar workflows?

**Status:** research only. Synthetic drawings, real programs (EZ-FAIR extraction, EZ-CAD solid modeling,
BEAN drawing review and RFI generator). Three seeds, receipts in
[`experiments/multi_tool_workflow_2026-12-08/`](experiments/multi_tool_workflow_2026-12-08/).
`causal_learning_demonstrated: false` in the ledger (`BEAN-LESSON-0010`).

Reproduce: `python -m bean.evaluation.multi_tool_workflow_lab --seed 7` with the ecosystem on
`PYTHONPATH` (about 5 minutes; 843–846 EZ-FAIR extractions and 660–678 EZ-CAD solids per seed). Code:
`bean/evaluation/multi_tool_workflow_lab.py`.

## What was built on (no new learner)

`ExperienceCycle` from PR #587: SpongeTD through `LearningRuntime`, the hash-chained `ExperienceBank`,
`evaluate_transfer` on probes, `audit_transfer` on disjoint holdouts against frozen, no-memory,
grammar-matched and strong (safe-default) controls, the Contradiction Court and scored checkpoints. One
extension: a task may report actions whose tool is unreachable. The cycle never chooses those. In
evaluation it abstains rather than fall back to an action whose learned value is negative; in learning it
abstains only once every reachable action has been tried enough and learned to fail. A never-visited state
has no learned values, so BEAN acts there. An abstention scores minus the observation cost, outside the
+10/−20 scale, so "don't know" is cheaper than a wrong answer by design.

Every task is a real PDF. Each episode chains: **EZ-FAIR** `extract_candidates` → **BEAN** drawing review
(`pypdf`, independent of EZ-FAIR's parser) → a strategy → **EZ-CAD** `inspect` or BEAN's own estimate or
an RFI → an outcome checked against the generator's true part, which BEAN never sees.

## Two lessons

**`estimate-trust`** is PR #587's lesson space, learned there on drawn-curve length (the same 240 tasks).
Here it is carried, unchanged, into material-volume estimation from drawings: `coarse` is BEAN's
polygonal estimate of the reviewed geometry, `fine` builds the part in EZ-CAD. The state is #587's: how
far apart estimates with 8 and 4 polygon sides are, relative to the tolerance.

**`information-sufficiency`** decides whether to proceed or request clarification. State v1 is
`[review says information is missing]`; v2 adds `[a package document supplies it]`. Learned on tapped
plates with or without a thread size. The untrained default is `clarify` (asking is the conservative
default), so a learned `proceed` is never inherited from action order.

## Results (seeds 7 / 11 / 23; mean reward per task, +10 correct, −20 wrong, minus tool cost)

### Transfer into unfamiliar workflows

| Lesson → family | Decision (all seeds) | Held-out: lesson vs best control |
| --- | --- | --- |
| estimate-trust → **drilled plates** | **accepted** | 6.6 / 7.95 / 6.6 vs 3.0 / 3.75 / 3.0 |
| estimate-trust → **round flanges** | inconclusive | lesson and safe default choose the same (EZ-CAD) everywhere |
| estimate-trust → **undeclared pockets** (negative control) | **rejected** (Contradiction Court conflict opened) | −22.05 / −22.05 / −22.65 vs −21.0: both estimates agree and are wrong |
| information-sufficiency → **pockets per CAD model not supplied** | **accepted** | 8.13 / 7.81 / 7.94 vs −6.19 / −2.75 / −4.25 |
| information-sufficiency → plates, flanges (inside the volume workflow) | **accepted** | 9.5 vs −5.94 / −5.94 / −5.13 (plates) and −5.94 / −3.5 / −14.06 (flanges); the best control each time is the random one |
| information-sufficiency → undeclared pockets (inside the volume workflow) | inconclusive | lesson and safe default both ask |

### Refusal, then experience, then certified improvement

`info-standard`: `4X TAP THRU PER SYN-STD-12`, and the package includes that standard, so asking is an
unnecessary hold.

- **v1 state cannot see the difference.** Transfer: inconclusive. After the refusal BEAN asks and scores −23.0
  (measured). Recorded as a limit of the abstraction.
- **v2 state, before any experience there:** transfer inconclusive (it has never seen `[missing, delegated]`),
  so the refusal makes it ask. This consequence follows from the receipt's decision; it was not separately scored.
- **v2 after 20 episodes in that family:** re-audit **accepted** on every seed: 9.5 vs −23.0 for frozen,
  no-memory, safe default and the hand-written rule, and vs −6.75 / −7.56 / −2.69 for the random control. On
  the source family it still scores 8.44 / 8.19 / 8.25 vs −10.25 / −7.25 / −8.0: no forgetting.
- **What that certifies, exactly:** frozen, no-memory, safe default and the hand rule are all the same policy
  here ("always ask"), because asking is the chosen default; and every `info-standard` task has the same state
  and the same right answer. So the re-audit certifies that BEAN learned, from 20 outcomes, to proceed on a
  state bit a person designed. It does not certify that BEAN discovered the distinction.

### One composed workflow after restart (sufficiency, then estimation)

| Family | BEAN (both lessons) | Hand rule (ask if missing, else EZ-CAD) | Estimation only | No memory |
| --- | --- | --- | --- | --- |
| Drilled plates | **6.9 / 6.6 / 7.2** (EZ-CAD on 9 / 11 / 7 of 40) | 3.0 | 6.9 / 6.6 / 7.2 | −23.0 |
| Round flanges | 3.0 | 3.0 | 3.0 | −23.0 |
| Undeclared pockets | 7.0 (asks on 40 of 40) | 7.0 | −27.0 | 7.0 |

Combining the lessons never beats the best single alternative in any one family: on plates and flanges it
equals estimation alone, and on undeclared pockets it equals the hand rule. What it does is be best-or-tied in
**every** family, where each alternative fails somewhere: estimation alone scores −27.0 on undeclared pockets,
the hand rule 3.0 on plates (it always pays for EZ-CAD), and no memory −23.0 on plates and flanges (a
consequence of choosing "ask" as the untrained default). On plates BEAN builds 3.6–5.7 times fewer CAD solids
than the hand rule for more than twice its mean reward.

### EZ-CAD unavailable (after restart, 40 unseen plates)

| | Answered | Wrong answers | Abstained | Cheap estimate right on the abstained tasks | Mean reward |
| --- | --- | --- | --- | --- | --- |
| BEAN | 31 / 29 / 29 | 1 / 0 / 3 | 9 / 11 / 11 | **0%**: every abstention was warranted | 6.0 / 6.25 / 4.0 |
| No memory | 40 | 10 / 11 / 14 | 0 | — | 1.5 / 0.75 / −1.5 |

On the tasks BEAN answered, its accuracy (96.8% / 100% / 89.7%) is *identical* to no memory's on those same
tasks, because both answer with the same cheap estimate. The whole gain is in declining the tasks where that
estimate fails. BEAN still answered wrongly on 1 / 0 / 3 tasks it did not decline.

### Retention

Scored checkpoints saved on every seed; the restored Q tables equal the pre-restart tables exactly. The
`ExperienceBank` journal (432 events per seed) replays and verifies its SHA chain.

## Failures and corrections, kept on record

1. **Action order masqueraded as learning.** The first run used `("proceed", "clarify")`. On `info-standard`
   an *untrained* zero Q table picks the first action, `proceed`, which happens to be right. The audit then
   could not credit the learned policy (it tied frozen and no-memory) and refusal fell back to `clarify`,
   making BEAN worse than doing nothing. The order is now `("clarify", "proceed")`: the conservative default
   is to ask, and any later `proceed` must be earned. The scoring criteria were not changed.
2. **A real defect in the drawing review.** Two dimensions with identical text (a 4.000 × 4.000 plate) were
   merged into one. Fixed: only note-type requirements are deduplicated.
3. **An invalid generator.** Early plate specs allowed holes that overlap on one row, so the "true" volume
   was wrong. Specs now require pitch > 1.25 d and d < 0.6 W.
4. **Independent review before publication** found, among others: a PO/drawing mismatch crashed the package
   run; an open RFI could still yield a "ready" package; hole notes were ignored by geometry; unrecognized notes
   were silently dropped; the LLM guard admitted digits from the drawing hash; "package support" could come from
   any document rather than the one the drawing references; PM completions with no operator or a blank result
   counted as verified; and several numbers in this document did not match the receipts. All were fixed and
   covered by tests; the lab was rerun and its decisions and numbers were unchanged.
5. **The estimate lesson cannot handle undeclared geometry.** On undeclared pockets every estimator is wrong.
   The fix is not a better estimate; it is the sufficiency lesson asking first. Both results are reported.

## Limits

- Synthetic drawings and parameter ranges; one page each; reportlab text, not scanned drawings.
- Human-designed abstractions remain: the state buckets, the note grammars, the reward scale and tool costs.
  v2's extra state bit was added by a person after v1's limit showed; BEAN did not discover it.
- Frozen and no-memory controls coincide (both start from an empty Q table), as in PR #587.
- The sufficiency lesson v1 is equivalent to a one-line rule; its value is that it was learned from
  outcomes and could later be overturned by experience, which v2 shows.
- The "fine" tool is exact for these shapes; a family where EZ-CAD itself is approximate is not tested.
- Rewards come from the generator, not from an attested independent evaluator.
