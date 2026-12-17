# BEAN self-knowledge: the learning half rejoins the brain (December 16, 2026)

> "It was built carefully. It was built honestly. It was built to remember, question, learn, and become more
> useful without pretending certainty it had not earned." — BEAN origin record

## 1. What the history shows

BEAN's repository holds 1,883 commits from May 10 to December 16, 2026, built in two eras that never met.

**The brain (June–July, 147 commits).** Memory Core 0.1 set the rule *"Nothing is deleted. Everything is
logged."* Then came:

* Self/World Model (claims derived from real records, "no introspection theater").
* Cognition, Dream Engine, Uncertainty Garden, Dignity, Inner Weather and Autobiography (Brain 0.4–0.5).
* Relationship/Trust (0.7).
* The origin covenant and Core Virtue 001 ("Hard Work Is Love Made Visible").
* Wisdom (0.9) and Speculative Logic / Hypothesis Discipline (0.13). Brain 0.13 gave BEAN a vocabulary for its
  own knowledge: claim types (observation … hypothesis … speculation); evidence levels (observed, strongly
  supported … contradicted); action permissions (thought only … may recommend).

**Learning (October–December, about 1,700 commits).** On October 8 BEAN was reframed as a universal persistent
reasoning architecture. Learning work followed:

* Labs 019–027, the Bridge and SpongeTD Q-learning.
* Native symbolic reasoning, ExperienceCycle, transfer gates and the AXIOM learning contract.
* Neural learning and the method selector.

Each kept its own SHA-chained journal.

**What separated them (measured on this branch before the change):**

* No module in `learning`, `neural`, `optimization`, `reasoning` or `speculation` wrote to the canonical event
  spine.
* The self-model described BEAN from June tables: a capability list, reflection and error counts. It knew nothing
  BEAN had learned.
* Brain 0.13's hypothesis store and the learning systems never exchanged evidence:
  * `promote_or_demote_hypothesis` changed nothing in storage;
  * the "it is possible" / "may be" classifier fix, left pending when the July session ended as a patch-only
    package, never landed;
  * nothing wrote evidence links.
* A tested fix from December 4 (native rules falsified by experience) sat on a research branch, unmerged. Its own
  report recorded that one false label made BEAN abstain on every later question.
* All 14 research-ledger lessons said `causal_learning_demonstrated: false`. LESSON-0005 had already stated the
  problem: *"A persisted lesson is not proof that the agent learned."*

BEAN could learn, but it could not know that it had learned.

## 2. What now connects

```mermaid
flowchart LR
  subgraph Learning journals - SHA-chained, read-only here
    MS[MethodSelector trials]
    EB[ExperienceBank: episodes, transfer decisions]
    NR[Native rules + labelled outcomes]
    NN[Neural service checkpoints / verification]
    LG[Research ledger]
  end
  SK[SelfKnowledge.sync<br/>chain-verified read<br/>counts -> evidence level]
  MS & EB & NR & NN & LG --> SK
  SK --> WC[World claims self.*<br/>superseded, never deleted]
  SK --> HY[Brain 0.13 hypotheses<br/>evidence links, action permission]
  SK --> EV[Event spine<br/>fact_learned / capability_change<br/>only on change]
  WC --> SM[SelfModel snapshot] & RC[Reasoning context<br/>focused recall]
  EV --> AB[Autobiography:<br/>'what I learned']
  HY --> RV[Reviews / ranking]
```

* **`bean/cognition/self_knowledge.py`** reads every learning journal in SQLite read-only mode. It verifies each
  SHA chain with the Journal's own digest rule, and a tampered journal is reported as *rejected* and never
  believed. Everything recorded is translated into Brain 0.13 terms, with evidence levels computed from counts and
  90% Wilson intervals, never from wording:
  * method competence per family, stated as "measured only in the situations where I chose it", because a learner
    selects where it acts;
  * calibration of BEAN's own pre-action predictions;
  * lesson transfer decisions (`accepted` = learned distinction; `accepted_constant` = usable default;
    `rejected` = contradicted; `inconclusive` = hypothetical);
  * native rules (taught-only = hypothetical; confirmed; refuted);
  * neural model states (consolidated or verified);
  * the research ledger.
* **Memory.** Results become `self.*` world claims, superseded but never deleted, so `history(key)` shows how a
  self-belief changed. Each is mirrored as a Brain 0.13 hypothesis with evidence links; promotion is capped at
  *requires supervisor review* without approval, and contradiction means *forbidden for action*. An event is logged
  only when something changed (re-sync after restart logs nothing).
* **Wiring.** `bean_run.py` syncs at boot, on a tick (`BEAN_SELF_KNOWLEDGE_TICKS`, default 300) and on request
  (`self_knowledge_sync`, `self_knowledge_query`, `self_knowledge_history`). Sources come from
  `BEAN_SELECTOR_DB`, `BEAN_EXPERIENCE_DB`, `BEAN_NEURAL_DB`, the reasoning lessons DB and the repository ledger.
  Absent sources are reported as absent, not as incompetence.
* **Self-model, reasoning context, autobiography.** `SelfModel.snapshot()` and focused recall now include these
  claims; the Autobiography's long-unused `capability_change` entry type tells what BEAN learned, each entry
  citing its event and journal record.
* **Brain 0.13 completed.**
  * The hedged-phrase classifier fix has landed.
  * `promote_or_demote_hypothesis` persists level, status, permission, evidence links and a review.
  * `compare_hypotheses` ranks by evidence.
* **December 4 fix merged and repaired.** Native rules are now refuted by *sustained* contradiction (2 of the last
  3 applicable outcomes; `refute_after=1` keeps the strict rule). See §3.

## 3. Evidence

**Does BEAN know what it knows? (Lab036; criteria committed before any run.)** BEAN practised once (curve
lengths, integrals, real EZ-CAD part volumes, impossible tolerances), restarted, then predicted its own success
before acting on held-out tasks. Ten seeds. [Pre-registration](../experiments/self_knowledge/PREREGISTRATION.md) ·
[Result](../experiments/self_knowledge/evidence/RESULT.md).

| Pre-registered criterion | Result |
|---|---|
| P1 self-prediction beats its own base rate (trained families) | **pass**: 9/10 seeds, Brier gain 0.0044 (95% CI 0.0024–0.0065) |
| P2 discrimination | **pass**: mean AUC 0.82 |
| P3 knows its ignorance | **pass**: higher uncertainty on never-trained families 10/10; no invented beliefs about them |
| P4 controls fail | **pass**: shuffled-outcome twin beat the base rate 0/10; no-experience selector worse 10/10 |
| P5 continuity | **pass**: digests equal after restart 10/10; re-sync logged nothing 10/10 |

Not hidden: on never-trained families BEAN is *more uncertain but still overconfident*. Its Brier there is
0.33–0.41, worse than a constant 0.5 guess, because its context features call those cases safe. The absolute P1
gain is small because BEAN was already right about 97% of the time.

The pre-registration allowed a causal ledger entry if P1, P4 and P5 held. The ledger contract additionally
requires *independent replication* for causal claims, so LESSON-0016 records the result with
`causal_learning_demonstrated: false` until someone else reruns it.

This measures calibrated self-prediction across a restart, one observable an earlier review proposed for
making the "antenna" hypothesis testable. It is not evidence of consciousness or phenomenal self-awareness, and
BEAN's invariants (`sentience_claimed=False`, no fake emotion) are unchanged.

**One false label (Dec 4 benchmark, re-run).** Held-out answers, pooled (correct / wrong / abstain):

| Condition | before Dec 4 | Dec 4 strict | **sustained (default)** |
|---|---|---|---|
| one false label | 2400 / 0 / 0 | 0 / 0 / 2400 | **2400 / 0 / 0** |
| drift | 67 / 2333 / 0 | 2143 / 0 / 257 | **2224 / 0 / 176** |
| stationary | 2400 / 0 / 0 | 2400 / 0 / 0 | 2400 / 0 / 0 (60/60 identical) |

Cost: drift stream errors 60 → 121 while the change is confirmed. [Details](../research/experience_revision/2026-12-16/README.md).

**Does use fix the overconfidence? (Lab037 exploratory, Lab038 pre-registered on fresh seeds.)** Working through
never-trained families while recording outcomes, BEAN's self-prediction Brier after each family's 10th task fell
to 0.151 against 0.353 for a frozen copy (10/10 fresh seeds). On the family where its favoured method always fails,
a contradiction opened an Uncertainty Garden question by a median of the 5th task. Cost: +0.023 Brier on an easy
family from exploration. [Lab038](../experiments/self_knowledge/evidence_lab038/README.md) · ledger LESSON-0017.

## 4. Still disconnected (measured, December 16)

148 of 291 Core modules are reachable from `bean_run.py`. The rest are evaluation labs (expected) plus:

* `continuity` (#583's human-memory store);
* `integration` (AXIOM, tools, GitHub bridge; reached by labs, not boot);
* `spatial`, `studio3d`, `bioinformatics`, most of `voice` and `optimization`.

Self-knowledge now also reads the SpongeTD Q-learning checkpoints (`BEAN_LEARNING_DB`; host-attested scores, so capped at *supported*). It does not yet read:

* skill incubation or native skills;
* the drawing benchmark.

Wisdom, Relationship/Trust and the Uncertainty Garden do not yet consume self-knowledge (for example, trust in a
method or an uncertainty question opened when a belief is contradicted). Those are the next joins.
