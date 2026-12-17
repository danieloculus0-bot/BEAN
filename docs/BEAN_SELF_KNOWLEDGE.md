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

## 4. Investigating and acting on contradictions (December 17)

A contradicted competence belief opens a question that BEAN now *investigates* against its recorded outcomes:

* **Wrong feedback:** sources compared only within the same situation, so a checker of hard tasks isn't blamed.
* **Situation changed:** the best split between a period where the method worked and one where it failed.
* **Steady failure** and **recovery**.

A decisive test resolves the question, with every test written into the review and the event spine. A method
that stopped working, or feedback sources that disagree, count as contradictions even when the overall record
looks fine.

With `BEAN_SELF_CORRECTION=1` the conclusion changes what counts as evidence, through reviewed journal
revisions that are replayed on restart and never delete anything:

* stale outcomes from before a change are set aside;
* a wrong source's reports are set aside and its relationship trust is lowered.

When BEAN asks for help, the answer also grades its own quick method run in shadow, so it keeps learning while
asking.

| Lab (pre-registered) | Result |
|---|---|
| [Lab039](../experiments/self_correction/evidence/README.md) self-correction | drift 20/20 (switch after 5 trials vs 23); nulls held; **wrong feedback failed 13/20**, because BEAN retreated to asking and stopped gathering evidence |
| [Lab040](../experiments/self_correction/evidence_lab040/README.md) + learning while asking, fresh seeds | **all pass**: wrong feedback 20/20, drift 18/20, nulls 20/20. Shadow grading *without* self-correction made things worse. |
| [Lab041](../experiments/analogy/evidence/README.md) analogy (`analogy=True`) | recognises which known kind a new kind resembles (84%), no harm without structure; **reward gain failed 13/20**, real only where its usual method always fails |

Analogy from descriptions (December 17):

* [Lab042](../experiments/analogy/evidence_lab042/README.md) matched on "most equal features". It never trusted
  meaningless descriptions, but failed its reward criteria because an irrelevant feature diluted the matches.
* [Lab043](../experiments/analogy/evidence_lab043/README.md) learns which features matter (leave-one-out per
  feature). On fresh seeds it passed every criterion, at threshold: it beat outcome-only analogy in the first 5
  trials (16/20) and no analogy in the first 10 (16/20), with no harm when descriptions mean nothing.

**Wisdom.** Each conclusion now updates a Brain 0.9 loop signature (`self:situation_changed`,
`self:feedback_wrong`, …), and each self-correction is recorded as an `evidence_update` repair attempt.
Conclusions reached repeatedly become `self.patterns.*` beliefs ("I have concluded 3 times that a method stopped
working after a change"). With `use_patterns=True` an established "situation changed" pattern makes BEAN check after surprising failures and accept less evidence for a change; [Lab046](../experiments/self_correction/evidence_lab046/README.md) failed to exercise it (the pattern rarely formed in that world); the fair re-test [Lab047](../experiments/self_correction/evidence_lab047/README.md) passed: faster recovery after later changes in 19/20 fresh seeds, no cost when changes stop. Since [Lab048](../experiments/self_correction/evidence_lab048/README.md) the vigilance fades: BEAN records stable experiences too and is vigilant only while at least 2 of its last 6 experiences were changes (relaxed in 20/20 settled worlds, still vigilant in 19/20 changing ones).

**Lessons about sources carry over (`generalize=True`).** A source shown wrong in two task families is set aside
in every family; where it proves reliable in the same situations as another source, BEAN counts it again there.
[Lab044](../experiments/self_correction/evidence_lab044/README.md): better in a new family 20/20, lifted where the
checker had become honest 20/20 with no cost. [Lab045](../experiments/self_correction/evidence_lab045/README.md):
with a checker wrong only half the time, still better 15/20 and no harm; lifted early in only 1/20.

**Turning it on.** All of this is opt-in at boot:

* `BEAN_SELECTOR_DB=… BEAN_SELF_CORRECTION=1` enables investigation-driven self-correction, generalising
  lessons about sources, and pattern-driven vigilance.
* `BEAN_ANALOGY=1` adds outcome and description analogy.

A boot test on a journal where a method worked and then broke logged the investigation, the `forget_before`
revision and the wisdom pattern in the first session, and nothing new after restart.

## 5. Still disconnected (measured, December 16)

148 of 291 Core modules are reachable from `bean_run.py`. The rest are evaluation labs (expected) plus:

* `continuity` (#583's human-memory store);
* `integration` (AXIOM, tools, GitHub bridge; reached by labs, not boot);
* `spatial`, `studio3d`, `bioinformatics`, most of `voice` and `optimization`.

Self-knowledge now also reads the SpongeTD Q-learning checkpoints (`BEAN_LEARNING_DB`; host-attested scores, so capped at *supported*). It does not yet read:

* skill incubation or native skills;
* the drawing benchmark.

Wisdom, Relationship/Trust and the Uncertainty Garden do not yet consume self-knowledge (for example, trust in a
method or an uncertainty question opened when a belief is contradicted). Self-knowledge now feeds the Uncertainty Garden, relationship trust and Wisdom's loop and repair records (above); recurring patterns do not yet change behaviour.
