# BEAN universal experience cycle

One lifecycle for every capability, assembled from parts BEAN already had. No new learning engine.

```
recall → predict → select tool → act → independent outcome → evaluate (discrepancy)
→ retain (success or failure) → challenge → transfer test → held-out audit → scored checkpoint
```

| Step | What does it | File |
|---|---|---|
| recall | Q-values, prior transfer decisions, open contradictions, trials per tool | `bean/learning/experience_cycle.py` |
| predict | SpongeTD Q-value of the chosen action (expected reward); the discrepancy is stored per episode | `bean/learning/runtime.py`, `bean/optimization/sponge_td.py` |
| select / act | `LearningRuntime.choose` over a **lesson space**, then the tool is called through the registry | `bean/runtime/ecosystem_tools.py` |
| outcome | checked against an independent reference (closed form), never the estimator itself | `bean/runtime/estimation_tools.py`, EZ-FEA |
| retain | hash-chained `ExperienceBank` episode receipts: successes and failures alike | `bean/learning/experimental.py` |
| challenge / revise | a failed transfer, or a human rollback in AXIOM, opens a Contradiction Court conflict; the newest transfer decision wins | `bean/cognition/contradiction_court.py` |
| transfer | `evaluate_transfer`: the lesson vs the safe default on paired probes | `bean/learning/transfer_gate.py` |
| measure | `audit_transfer` on disjoint held-out tasks vs frozen, no-memory, grammar-matched and strong controls | `bean/learning/transfer_holdout.py` |
| persist | SpongeTD scored checkpoint (30+ validation tasks); unscored learning is *not* restored | `bean/optimization/sponge_td.py` |

The policy is keyed by the lesson (`estimate-trust`), not by the domain, so any task family that maps into the same abstract state can share it. That mapping is written by a person for each family. BEAN learns the policy over it, not the mapping itself.

## Experiment: when can a cheap estimate be trusted?

Each task asks for a quantity within a tolerance. BEAN can submit a cheap coarse estimate or pay for a fine one. It first takes two cheap estimates (at n and n/2); the state is `round(log2(gap / tolerance))`, where gap is their relative difference. Reward: +10 if within tolerance, −20 if not, minus the cost (probe 1, fine 6). Always choosing fine scores 3.

| Family | Role | Tool | Independent truth |
|---|---|---|---|
| spatial | source (learn here) | `spatial.polyline_length`: drawn curve by n segments | closed-form arc length |
| math | target | `math.midpoint_integral` | closed-form antiderivative |
| fea | target | **`ez-fea.axial_bar_solve`**: the real EZ-FEA solver, via its manifest | `F/E ∫dx/A(x)` for a tapered bar |
| periodic | negative control | midpoint rule on `1 + cos 2πkx`, with k a multiple of 16 | 1 (the coarse samples alias to 2: the two estimates agree and are both wrong) |

Run it yourself: `python -m bean.evaluation.universal_transfer_lab --seed 7` (EZ-FEA on `PYTHONPATH`). CI uploads the seed-7 receipt as an artifact.

### Results (mean reward; measured, three seeds)

| | seed 7 | seed 11 | seed 23 |
|---|---|---|---|
| Source learning curve (per 40 episodes) | 0.9 → 7.05 | 1.05 → 7.5 | 2.85 → 7.5 |
| Unseen source tasks: learned / always fine / no memory | 7.05 / 3.0 / −0.75 | 7.65 / 3.0 / 2.25 | 7.35 / 3.0 / 0.75 |
| **math**: held-out, lesson vs best control | **accepted** 6.15 vs 3.0 | **accepted** 7.2 vs 3.0 | **accepted** 6.0 vs 4.05 |
| **EZ-FEA**: held-out, lesson vs best control | **accepted** 8.1 vs 4.5 | **accepted** 7.65 vs 3.0 | **accepted** 6.6 vs 3.0 |
| **periodic**: probe advantage | **rejected** −24 | **rejected** −24 | **rejected** −24 |
| Policy identical after restart | yes | yes | yes |
| Periodic after restart: honoring the refusal vs ignoring it | 3.0 vs −21.0 | 3.0 vs −21.0 | 3.0 vs −21.0 |

The refusal is what changes later behavior. After a restart, BEAN reads its own transfer receipt, uses the fine tool on aliasing tasks, and gets them right, while still using the lesson on math and EZ-FEA work.

### Failures found along the way (kept on record)

1. **The greedy learner never explored.** On the first run every Q-value for "coarse" stayed exactly 0.0: SpongeIntuition tried "fine", got a positive reward, and never tried anything else. The result was always-fine, indistinguishable from the safe default, so every transfer was (correctly) inconclusive. Fix: the cycle requires each tool to be tried 3 times per state before trusting the policy, by narrowing `legal_actions`. The learner itself is unchanged.
2. **The first frozen control was badly chosen.** A snapshot taken after 20 episodes already held the whole lesson (it scored the same as the final policy on unseen source tasks), so math and EZ-FEA were rejected for "not beating frozen". The frozen control is now the learner *before* the source lesson, which is the standard transfer control. Observation: this lesson forms within 20 episodes.
3. **The first source domain was unsuitable.** Polygon area by grid sampling converges erratically: coarse answers were wrong even when two estimates agreed. It was replaced by curve length, which converges smoothly. The lesson genuinely does not hold for grid sampling.

### Limitations

- The state abstraction is hand-written per family. Transfer here means *the policy* carries over, not that BEAN discovered the analogy.
- The frozen control (an empty policy) and the no-memory control choose the same actions here, so they are not independent evidence.
- All tasks and tolerances are synthetic. The periodic family is deliberately adversarial.
- The audit's own receipts mark the evaluator as caller-supplied: `independent_evaluator_attested: false`.

## BEAN ↔ AXIOM exchange (`LessonExchange` in `bean/integration/axiom_experience.py`)

- **BEAN → AXIOM:** only a lesson with an accepted held-out audit is *proposed* (`learning_proposals`, target `bean_lessons`, with its audit hashes). It is never applied by BEAN on AXIOM's behalf. Refused lessons are never proposed, and proposing twice doesn't duplicate.
- **AXIOM → BEAN:** `sync()` imports findings a person approved (`approved_for_human_execution`) as exchange receipts, with approver and finding hash. A rollback retracts them. Unreviewed proposals never cross.
- **Rollback of a BEAN lesson:** BEAN records a rejected transfer ("rolled back in AXIOM by …"), opens a Court conflict, and uses the safe default for that family from then on.

## Toolbox and coverage

`register_ecosystem_tools` registers each portfolio program's read-only manifest operations. With the CI checkouts, **EZ-CAM** (5 operations) and **EZ-FEA** (1) are live. **AXIOM** and **EZ Methods** are reached through the adapter. **EZstimate** is installed but has no `ezstimate.agent` manifest yet. **EZ-CAD, EZ FAIR, EZ PPAP and EZ Office** are not installed in this environment. The disconnected programs are listed with their reasons, not hidden.

The coverage matrix lives in code (`bean/learning/coverage.py`) and a test holds every row to the repository. Integrated: SpongeTD, LearningRuntime, ExperienceBank, transfer gate, held-out audit, Contradiction Court, tool registry, estimation tools, AXIOM exchange. Adapter: the experience ledger. Partial: the challenge gate and strategy selection. Disconnected: native reasoning skills and the drawing benchmark. Research only: the persistent ledger (experiment branches).

## Pass III additions (2026-12-16)

* **Strict transfer audit (default):** `ExperienceCycle.transfer` now also compares the lesson with every
  "always take action X" policy and requires a paired one-sided 95% lower bound above zero against every control
  (≥30 held-out tasks, otherwise *inconclusive*). `strict_audit=False` reproduces the old audit. Lab034: coin-flip
  nulls 2/20 → 0/20 accepted, real math transfer 20/20 under both. The universal lab's math and FEA acceptances
  were re-run under the strict audit with the real EZ-FEA solver and hold on 5/5 seeds.
* **Method selection above the cycle:** `bean/learning/method_selection.py` lets BEAN choose between this cycle's
  SpongeTD lesson, a NeuralQ lesson, deterministic tools and asking, by predicted utility, with a journal-backed
  record and Contradiction Court conflicts when trust breaks. See
  [Pass III](BEAN_LEARNING_INTEGRITY_PASS_III_2026-12-16.md).
