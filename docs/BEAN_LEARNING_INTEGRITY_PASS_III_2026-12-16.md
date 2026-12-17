# Pass III (2026-12-16): neural integrity, honest gates, method selection, longitudinal growth

Continues PR #603 (stdlib neural learning) and Pass II (#593, which carries #583–#587). Synthetic tasks only;
outcomes are checked against independent closed-form references. Every number below is regenerated from raw
per-seed JSON by `experiments/learning_integrity/scoreboard.py` → [SCOREBOARD](../experiments/learning_integrity/evidence/SCOREBOARD.md).

```text
BEAN CONTEXT ACK v1
Task: continue from PR #603 head; reconcile with #583-#587/#593; fix neural integrity findings; honest promotion
      gates; replay comparison; measured method selection; multi-tool cycle through real portfolio tools;
      longitudinal growth; stronger evaluation
Existing systems checked: BEAN main 083f695; #593 head 9fa23a0 (contains #583 and #587->#586->#585->#584);
      #603 head 2e71f88 (all 17 workflows green at that head); EZ-FEA claude/capability-manifest 544498b;
      EZ-CAD claude/capability-contract 0f3b26a (cadquery installed locally)
Confirmed assets reused: ExperienceCycle, ExperienceBank, LearningRuntime/SpongeTD, scored checkpoints,
      transfer gate + held-out audit, Contradiction Court, ToolRegistry/register_ecosystem_tools, estimation
      tools, universal_transfer_lab tasks, autodev Journal, sponge_codec, score_memory, NeuralQ, SparseMLP,
      LearnedRecall, NeuralLearningService
Ledger/scoreboard reviewed: research/learning_ledger.jsonl (0001-0011); docs/STATE_DISCOVERY_LAB.md finding
      on transfer-gate null certifications; Lab030/031 scoreboard; persistent_ledger branch NOT CHECKED
Current evidence: local full suite on this branch 1,811 passed / 164 skipped / 0 failed (test_html_browser and
      torch-only suites excluded); exact-head CI NOT YET RUN for this branch
Unknowns/conflicts: confidentiality policy repository not readable from this session (owner authorized the
      earlier push); AXIOM, EZ-FAIR, EZ-CAM, EZstimate, PM Tracker checkouts not attached, so their cross-repo
      tests skipped
Minimum proposed change: neural service v2; strict audit option (default in ExperienceCycle); MethodSelector;
      replay strategies inside LearnedRecall.fit; four labs; docs
Runtime/behavior-policy changes: ExperienceCycle.transfer now requires beating every constant action with a
      paired 95% lower bound (strict_audit=False reproduces the old audit); neural service serves only
      checkpointed weights
```

## 1. Consolidation

Branch `claude/experiential-neural-integration` = #593 + #603 + current `main` (one README conflict, resolved by
keeping both sections). No new memory system or cognition engine was added: every new mechanism writes to the
existing SHA-chained `Journal` and is listed in `bean/learning/coverage.py`.

## 2. Neural learning integrity (review findings on #603)

| Finding | Fix (bean/neural/service.py v2) | Test (bean/tests/test_neural_integrity.py) |
|---|---|---|
| Identical feedback retrained weights despite DB dedup | Exactly-once credit per (experience SHA, model lineage) in `neural_credit_v2`; awake learning is rebuilt after restart by replaying credited experience with experience-seeded shuffles and checked against the last recorded weight digest | duplicate before and after restart: weight digest and gradient-update count unchanged; exactly one credit row |
| Mutable working model reported as "promoted" | Serving uses checkpointed weights only. States by digest: `provisional` (awake updates since checkpoint), `consolidated` (passed promotion), `verified` (independent final evaluation recorded for exactly those weights) | served digest unchanged while working model learns; `verified` only for the matching digest |
| Episode ids could merge unrelated transitions | Internal episode key; a used id is refused; episodes active at shutdown are marked `interrupted` and cannot be resumed | reuse and post-restart resume both raise |
| Interrupted writes / replay / altered receipts / corruption | Experience rows re-hashed on open; checkpoint weights must match recorded digest; journal SHA chain | credit write fails mid-update → restart holds only credited learning → retry credits once and reaches the same digest as an uninterrupted run; edited experience row and edited checkpoint both rejected |
| Experience → weights → evaluation → checkpoint relation | `lineage()`: credits (digest before/after, update count) → checkpoint (parent lineage, trained-through sequence, SHA of training-experience list, evaluation SHA) → verification records | checkpoint's evaluation SHA equals the decision's |

## 3. Promotion gates and sleep

* **Recall promotion is now full-store.** Each promotion question is ranked against every memory BEAN has been
  shown outside the final split (hard negatives from other questions included). Promotion requires a better hit@1
  **and** a paired one-sided 95% bootstrap lower bound above zero.
* **Four disjoint splits** (train 60 / dev 15 / promotion 15 / final 10 %). Each promotion question is consumed by
  the first decision that uses it, so the same holdout cannot be optimized against repeatedly. The service never
  reads the final split; `final_events()` logs every external read.
* **NeuralQ promotion uses decision outcomes.** Sleep stages a candidate; promotion-split episodes then alternate
  between candidate and incumbent, greedy; promotion needs ≥30 episodes per arm and a positive lower bound on the
  difference in cumulative return. (Tested on a separable bandit: trained candidate promoted over the untrained
  incumbent.)
* **Sleep starts from the awake model.** After Lab032 (below), the default sleep adds **no extra replay**: it
  verifies the awake model on fresh full-store promotion questions and checkpoints it only if it wins. Replay
  strategies remain selectable (`consolidate(replay=...)`) and face the same gate.

### Replay strategies (Lab032) — negative result

Continual setting on the Lab031 memory world: topic set A, sleep, topic set B, sleep; 10% wrong labels; every
strategy receives identical feedback in identical order; full-store tests on never-seen people.

| (hit@1, mean over 5 seeds) | acquisition B | retention A | novel wording | untaught pairs |
|---|---:|---:|---:|---:|
| production lexical recall | 0.104 | 0.046 | 0.078 | 0.062 |
| **awake learning alone** | **0.108** | **0.154** | **0.136** | 0.012 |
| anchored (no-forgetting) replay | 0.096 | 0.130 | 0.106 | 0.006 |
| uniform historical replay | 0.078 | 0.080 | 0.074 | 0.004 |
| recent-only replay | 0.072 | 0.062 | 0.070 | 0.000 |
| prioritized replay | 0.060 | 0.072 | 0.084 | 0.004 |
| failure/contradiction replay | 0.072 | 0.084 | 0.056 | 0.008 |
| uncertainty × usefulness replay | 0.072 | 0.064 | 0.090 | 0.002 |

* **Every replay strategy scored below awake-only learning on acquisition + retention in every seed (0/5 for all
  six).** With an entity-disjoint development set (held-out people), the same held: uniform, failure and anchored
  replay were below awake on 3/3 seeds. Anchored replay hurt least.
* Diagnosis: early stopping often chose replay epochs (best epoch > 0 in most sleeps) because they improved a small
  development set (≈60 questions at ≈7–15% accuracy, a handful of hits), while never-seen-entity accuracy fell:
  selection on noise. Historical replay versus recent-only made no material difference.
* Awake learning beats production lexical recall on retention (0.154 vs 0.046) and novel wording (0.136 vs 0.078),
  ties it on acquisition at this data size, and is **worse** on untaught associations (0.012 vs 0.062): BEAN does
  not invent pairings it was never taught, and its learned ranking crowds out the lexical match there.
* Consequence: default sleep no longer replays (above). Sleep-time reorganization that *improves* learning is not
  demonstrated; it remains open.

## 4. Transfer gate false certifications (Lab034)

Pass II found the existing audit had certified coin-flip policies. `audit_transfer` now optionally adds one
"always take action X" control per action and requires a paired one-sided 95% lower bound (normal approximation,
≥30 held-out tasks) above zero against every control and constant; ExperienceCycle uses it by default. On 20 seeds,
identical learned policies judged both ways:

| Target | legacy accepted | strict accepted |
|---|---:|---:|
| real transfer (math) | 20/20 | 20/20 |
| aliasing control (periodic) | 0/20 | 0/20 |
| null: coin flip per (task, action) | **2/20** | **0/20** |
| null: coin flip independent of action | 0/20 | 0/20 |
| null: inverted outcomes | 0/20 | 0/20 |

No loss of power on the real transfer; the false certifications disappear. Unit tests reproduce the uncovered-
constant case Pass II described (untrained default = safe default) and a noisy positive mean.

## 5. Method selection (Lab033) and the multi-tool cycle

`bean/learning/method_selection.py` predicts, before acting, each method's probability of success, uncertainty
and expected utility (hierarchical Beta: method → context → context in this family), including **ask**; acts;
records the verified outcome exactly once in the journal; files a Contradiction Court conflict when a method it
predicted to succeed keeps failing in a family; reports accuracy, reliability across families, cost, Brier
calibration, failure contexts and reward per method.

Methods offered: BEAN's SpongeTD lesson (ExperienceCycle), NeuralQ lesson, coarse estimate, fine estimate (BEAN
estimation tools, **EZ-CAD `inspect`**, **EZ-FEA `axial_bar_solve`**), Richardson extrapolation (two tool calls
combined) and ask. Real portfolio tools reached through their `axiom-capability/1` manifests: EZ-CAD 27
read-only operations, EZ-FEA 1. EZ-CAM, EZ-FAIR, EZstimate, PM Tracker, EZ-PPAP and EZ-Office were not callable
in this environment and were not simulated.

Eight seeds. Each seed: one session of practice (≈325 tasks across curve length, integrals, EZ-CAD part volumes
and impossible-tolerance integrals), **restart**, then evaluation on unseen tasks and on never-trained families.
Mean reward per task (correct +10, wrong −20, minus cost):

| Family | | BEAN selector | best single method chosen on dev | oracle | seeds selector > best fixed |
|---|---|---:|---:|---:|---|
| curve length | unseen | 7.62 | 7.33 | 8.72 | 5/8 |
| integrals | unseen | 5.60 | 6.47 | 7.78 | **2/8** (worse) |
| CAD part volume (EZ-CAD) | unseen | 6.57 | 5.53 | 7.33 | **8/8** |
| tapered bar (EZ-FEA) | never trained | 7.42 | 6.53 | 8.47 | 5/8 |
| impossible tolerance | never trained | −1.00 (asks) | −27.00 | −1.00 | **8/8** |
| CAD with undeclared holes | never trained | −2.91 | −1.61 | 6.32 | 0/8 (worse) |
| aliasing integrals | never trained | −21.00 | −21.00 | 3.00 | 0/8 (ties) |

* **Simpler methods discovered:** on unseen curve-length tasks BEAN chose Richardson extrapolation (two cheap tool
  calls combined) 204 of 320 times and its own learned lessons 43 times.
* **Insufficient knowledge recognized and transferred:** asking was learned from impossible-tolerance *integrals*
  and applied to impossible-tolerance *curves* it had never seen (8/8 seeds).
* **Where the frozen selector fails it revises online:** inside the never-trained families, reward rose from the
  first half to the second in 8/8 seeds on undeclared-hole CAD (−2.22 → −0.08), aliasing (−8.71 → +0.25) and
  impossible tolerance (−4.21 → −1.72), and 6/8 on FEA; 1–3 Contradiction Court conflicts were filed per seed in
  the two families whose cheap methods broke.
* **Controls:** a selector trained on shuffled outcomes and a cold (memoryless) selector both mostly ask (−1),
  never matching the trained selector on any trainable family. Restart restored the selector, SpongeTD table and
  NeuralQ weights by digest in every seed.
* **Not better everywhere:** on integrals the best fixed method (one of BEAN's own learned lessons) beat the
  selector in 6/8 seeds; between-seed sd of the selector's margin is 0.5–1.8 reward units. The selector cannot
  detect undeclared CAD holes or aliasing from its context features at first sight — the features say "safe".

## 6. Longitudinal growth (Lab035)

One persistent BEAN through six restarted sessions, four seeds: S1 curve + integrals; S2 + CAD volume (EZ-CAD);
S3 + tapered bars (EZ-FEA); S4 EZ-CAD removed; S5 EZ-CAD back with 40% of parts carrying undeclared holes; S6 +
aliasing integrals + impossible tolerance. Every family seen so far is re-tested on fresh tasks after every
session. BEAN allocates practice from its own record (lower own reward → more practice; new families weighted up).

* **Acquisition and transfer:** zero-shot → after practice: CAD −1.15 → 5.87; FEA 4.70 → 7.18; drifted CAD
  −2.45 → 2.30; aliasing −21.0 → −1.17; impossible tolerance −21.0 → −1.00 (= oracle, by asking).
* **Retention:** across 4 seeds × 6 sessions, 5 family-session regressions of more than 2 reward units were
  observed (integrals 3×, FEA 1×, drifted CAD 1×); every other re-tested family-session held or improved.
* **Adaptation to a lost tool (S4):** with EZ-CAD gone, CAD reward fell 6.17 → 4.92 while the best single method in
  hindsight fell to −0.25; BEAN switched to cheap estimates and asking where they were unsafe. With EZ-CAD back
  (S5) it recovered to 6.20.
* **Correction of a learned trust (S5):** cheap methods it had learned to trust on CAD parts now fail on 40% of
  them; after practice it reached 2.30 on the drifted family, **below** "always use EZ-CAD" (3.00 in hindsight),
  without damaging the clean CAD family (6.20).
* **Selection effectiveness over time:** gap to oracle on curve length 1.70 (S1) → 0.70 (S6); CAD 1.13 (S2) →
  0.70 (S6); integrals 1.95 → 1.80 (little change).
* Curriculum quirk found while reporting: when two families are new in the same session, the second receives a
  larger weight than the first (the weight is computed from a growing maximum). It changes practice allocation
  only; it is disclosed, not fixed, in this run.

## 7. Re-run of earlier transfer results under the strict audit

Pass II asked that earlier acceptances be re-run once a best-constant control existed. The universal transfer lab
(`bean.evaluation.universal_transfer_lab`, now with the real EZ-FEA solver) on seeds 7, 11, 13, 17, 19:
math and FEA transfers **accepted on 5/5** with paired lower bounds against every constant action; the aliasing
control **refused on 5/5**. Evidence: `experiments/learning_integrity/evidence/universal_transfer_strict/`.
**Full-ecosystem re-run (after Axiom_Beta access was granted):** with AXIOM 5e5f3be, EZ-CAD, EZ-CAM, EZ-FEA,
EZ-FAIR, EZstimate and PM Tracker at the commits the workflows pin, Python 3.12, all AXIOM cross-repo suites pass
(experiential loop, universal walkthrough, Favorites connector, mounting-plate acceptance, multi-tool lab: 39 + 34
+ 6 tests). Regenerating Pass II's multi-tool seed-7 receipt under the strict audit first exposed a flaw in this
pass: three acceptances Pass II itself had flagged as "behaves like always proceed" were rejected, and BEAN then
fell back to the safe default ("clarify"), whose reward is −23 against +9.5. The audit now distinguishes them:
a lesson that beats every named control (safe default included) with a positive paired bound, and that no
constant action demonstrably beats, is **`accepted_constant`** — used, labelled a family-wide default, never
exported to AXIOM as a lesson and never counted as a certified distinction. With that, every reward and action in
the regenerated receipt equals the committed one; only those three labels change. State discovery seed 31 still
certifies BEAN's self-found feature. Lab034 was re-run: nulls 0/20 under either label. The regenerated receipts
sit beside the originals (`seed7_strict_audit.json`, `seed31_strict_audit.json`); the originals are kept.

## 8. Bugs found in my own work this pass (kept)

* Lab035 run 1: task ids collided between `cad-plate` and `cad-drift`, so cached observations, tool results and
  selector trial ids were silently shared across different tasks. The run is preserved under
  `lab035_run1_invalid_task_id_collision/` and marked invalid; ids now carry the full family name and the
  executor refuses a cache hit from a different task object.
* Method-selector thresholds were first set too high: a learner that stops using a failing method after two
  failures never accumulates 10, so no conflict was filed. Lab033 was re-run after the fix.

## Limits

* All tasks and memories are synthetic; rewards and labels are host-attested; truths are closed-form.
* Context features (gap, tolerance buckets) and task families are designed by people; BEAN learns the policy and
  the method choice over them, not the abstractions.
* Associative learning beyond word associations (structure, causality, analogy; brief §5) was **not attempted**
  in this pass.
* Axiom_Beta is now private. Public CI needs a read-only token secret (`AXIOM_READ_TOKEN`) to check it out;
  the three affected workflows fail with an explicit message until it exists.
* Exact-head CI has not run at the time of writing; see the PR.
