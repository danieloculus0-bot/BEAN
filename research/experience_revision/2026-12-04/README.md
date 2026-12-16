# Experience-falsified native rules: matched drift benchmark (2026-12-04)

**Status:** synthetic and locally executed. The exact-head GitHub CI for this branch has not been run. This is not evidence of general learning or transfer.

## Gap closed

Before this change, `NativeReasoningService.feedback()` stored a refuting host outcome for a `local_rule_applied` inference as a text reflection. However, `LocalReasoner.reason()` never read feedback, so a refuted rule kept being applied unchanged forever. Experience was **stored but did not change decisions**, which is the gap named in Lane B of the directive. Composite programs already had this protection (`composition._refuted_program_signatures`), but primitive rules did not.

## Change (reuses existing machinery, no new store)

- `LocalReasoner.labeled_observations()` joins the journal's feedback events to their inference receipts. Each pair becomes a (question, host label) observation.
- `reason()` excludes retained rules that any labelled observation contradicts. If every rule is refuted, BEAN answers only when **all** grammar hypotheses that are still consistent agree on the answer (version space). Otherwise it abstains.
- `learn()` checks candidate hypotheses against prior labelled experience as well as the new teaching examples. A refuted operation cannot be relearned just by supplying fresh examples, and experience can resolve teaching that would otherwise be ambiguous.
- `feedback()` calls `revise()`. With at least 3 distinct labelled questions and exactly one surviving hypothesis, BEAN retains a new rule with `origin: host_feedback_revision` and `revises_rule_ids`. Refuted rules remain in the SHA journal and are never deleted.
- Journals without feedback produce byte-identical rule records and the same answers as before.

## Protocol (declared in the harness docstring before running)

`run_drift_benchmark.py`, with an oracle written independently of `local_reasoner.py`. The run covers 30 seeds × 2 grammars (tags, gauge) × 3 conditions. Each seed proceeds as follows:

1. BEAN is taught 3 examples that uniquely identify rule A.
2. A stream of 12 questions follows. Every answered question receives host feedback.
3. BEAN restarts (the SQLite store is reopened).
4. BEAN answers 40 fresh held-out questions, with no feedback.

- **drift:** the world switches to rule B ≠ A after teaching.
- **stationary:** the world stays A.
- **false_label:** the world stays A, but one stream label is deliberately wrong.

The baseline arm is unchanged `main` at `ce52a7e2473297e3d405dde75b6c804c9198f684`, run from a separate git worktree. Both arms use identical tasks and seeds.

## Results (held-out, pooled over 60 seed×grammar runs per condition; 2,400 questions)

| Condition | Baseline main correct/wrong/abstain | Candidate correct/wrong/abstain |
|---|---|---|
| drift | 67 / 2333 / 0 | **2143 / 0 / 257** |
| stationary | 2400 / 0 / 0 | 2400 / 0 / 0 (60/60 seeds identical) |
| false_label | 2400 / 0 / 0 | **0 / 0 / 2400** |

**Pre-registered criteria**

- Drift: the candidate's wrong count must be ≤ 50% of baseline (0 vs 2333) and its correct count must be ≥ baseline (2143 vs 67). **PASS**.
- Stationary: no regression. **PASS**.

Per seed under drift, the candidate scored more correct answers in 57 runs and fewer in 2. Those 2 are tag seeds 6 and 17, where the baseline's stale rule happened to agree with the new world more often; the candidate abstained instead and made no wrong answers.

## Negative findings (retained)

1. **Single corrupted label → permanent total abstention.** No hypothesis is consistent with a false label plus the true labels, so all held-out answers abstain (0/2400 correct, versus 2400 for the baseline). The current design has **no noise tolerance**. Abstaining is not answering wrongly, but in this condition it is a real loss of usefulness.
2. **The version space can stall.** In 7 of 30 tag-drift seeds, two hypotheses survived the first refutation. BEAN only answers questions where they agree, and those answers can never separate the two hypotheses. As a result it abstained on 34–39 of 40 held-out questions. Breaking the stall needs active probing (asking for a label on a disagreement question) or new teaching. That is **not implemented**.

## What this does and does not show

- **Shows:** host-reported outcomes now measurably change later native decisions across a restart, in the actual Core `NativeReasoningService` path, against a matched unchanged baseline.
- **Does not show:** cross-domain transfer, open-world learning, robustness to noisy labels, or any capability beyond the two closed synthetic grammars. Labels are host attestations, not independently authenticated truth.

## Reproduce

```bash
git worktree add ../bean-baseline ce52a7e2473297e3d405dde75b6c804c9198f684
python research/experience_revision/run_drift_benchmark.py --source ../bean-baseline --arm baseline_main --out base.jsonl
python research/experience_revision/run_drift_benchmark.py --source . --arm candidate --out cand.jsonl
python research/experience_revision/summarize.py base.jsonl cand.jsonl
python -m pytest bean/tests/test_experience_falsified_rules.py -q
```

SHA-256 digests of this run's files:

- `run_drift_benchmark.py`: `b2b387a383ccd8fcee8371bf15f4dc3b84fa24c7da1b0a8f588cb24c09c5065d`
- `local_reasoner.py`: `c58cb21a9a9b8dfd90e0eae056694a17beacb6f6121e39bd9202a9694ba3c26e`
- `reasoning_service.py`: `111be7b5c28612f49b2c261d44f914a2850b94616d40d544430036af140263a1`
- Baseline results (JSONL): `2ce98f1869ed903cf0191cd01815dadda068a9ff15477980e8d5c45caf2d4b6b`
- Candidate results (JSONL): `6df2dd6bde330cceaaf42c839f5cb3255e18312d7d83c678fca273c239660e43`
