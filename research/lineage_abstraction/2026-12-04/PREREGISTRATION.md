# Preregistration: lineage abstraction prior (LAP-20261204-A01)

Frozen before the confirmation block was executed. The development block
(`development_block.json`, world IDs 700000+/900000+, 20 seeds/family) was
inspected while the method was designed and is **not** confirmatory evidence.

## Question

When feedback is scarce, does BEAN's retained experience make its next
decision better or worse, and can BEAN decide for itself *what part* of its
past solutions is worth carrying forward?

## Baseline defect (measured before any code change, main `907586f`)

Core `revise_discovered_analogy` lets the parent's exact rule steer probes at
budgets <= 6. When a new world keeps the rule's *form* but changes its
channels/polarity, that steering made retained experience harmful: at 6
probes, 20 lineages x 3 families, revise 624/2880 blind cases vs cold 2208/2880.

## Candidate (`prior_mode="lineage"`)

From its own accepted revision ancestry, BEAN measures Laplace-smoothed
persistence of three descriptions of its past rules (exact rule, form +
operands, form only) and carries forward only the most specific level with
persistence >= 0.75 over >= 2 transitions. Exact -> legacy concrete prior.
Coarser -> focus probes and break exact training ties within same-form rules.
None -> generic search. Reward budget, tolerance, gap, fresh validation and
revision acceptance rules are unchanged. No family label is given.

## Design

Module `bean/evaluation/lineage_abstraction_transfer.py`, block
`confirmation` (lineage worlds 3000000+, held-out worlds 5000000+, disjoint
from development), 30 seeds x 3 families = 90 held-out worlds per cell,
48 withheld blind cases per world, budgets 2, 3, 4, 6, 8, 12. Lineage length
4 at budget 12. Arms: cold, passive, revise_concrete, revise_lineage, with
reward-call equality asserted for every trial. Abstention scores zero.

## Hypotheses and decision rules (all on the confirmation block)

- **H1 (primary):** `structure_persists`, budgets 3, 4 and 6: revise_lineage
  blind correct exceeds both revise_concrete and cold, each with exact
  two-sided paired sign test p < 0.01.
- **H2 (no loss where exact reuse is right):** `stationary`, every budget:
  revise_lineage >= revise_concrete - 1% of blind cases (43 cases).
- **H3 (bounded negative transfer):** `structure_changes`, every budget:
  revise_lineage >= cold - 5% of blind cases (216 cases).
- **H4 (insufficient history):** `single_ancestor`, budgets >= 4:
  revise_lineage >= cold - 5% of blind cases.
- **S1 (expected cost, reported not gated):** `single_ancestor`, budgets 2-3,
  revise_lineage may trail revise_concrete because an unevidenced single
  parent no longer steers probes.

**Promotion rule:** only if H1-H4 all pass does `prior_mode="lineage"` become
the Core default for `revise_discovered_analogy` (which the GitHub digital
cycle calls). Any failure keeps it opt-in and the failure is published.

## Not claimed under any outcome

Cross-domain transfer, open-ended abstraction, general intelligence or
consciousness. The grammar and the three abstraction levels are handwritten;
what BEAN learns is which level its own history supports. Scores come from the
repository's deterministic World fixture, not an independent assessor.

---

## Confirmation outcome for v1 (recorded after the run, criteria unchanged)

`confirmation_block.json`, report SHA-256
`35dd126da13b98d47a793e7ef923743a2278dcad32f80d8994b4a8085a71d9df`.

| Hypothesis | Result |
| --- | --- |
| H1 | **PASS.** b3: lineage 2832 vs concrete 432 vs cold 0 of 4320 (paired wins 50-0 and 59-0). b4: 3984 vs 672 vs 192 (70-1, 79-0). b6: 4253 vs 1133 vs 2976 (65-0, 28-1). All p < 1e-6. |
| H2 | **PASS.** Identical to concrete at every budget (exact level measured in 90/90 lineages). |
| H3 | **FAIL.** b6: lineage 2928 vs cold 3312 (-384 > 216 bound; 7 wins, 15 losses). The loss is abstention, not wrong answers: a wrong-form focus spent scarce probes before being abandoned. |
| H4 | **PASS.** b4 864 vs 528, b6 3134 vs 3024, b8 3936 vs 3888, b12 equal. |
| S1 | As expected: b2 445 vs concrete 541, b3 432 vs 576. |

**Decision per the promotion rule: v1 is NOT promoted. `prior_mode="lineage"`
remains opt-in.** This block is now development data for any revision.

## Amendment A (v2), frozen before the replication block

Change: the abstraction focus is applied only while some focused rule is
still tied with the best fresh loss overall. As soon as fresh evidence shows
every same-form hypothesis is worse than an outside one, probing reverts to
generic disagreement for that world. Nothing else changes.

Replication block: lineage worlds 7000000+, held-out worlds 9000000+, never
run before this amendment, 30 seeds/family. Same H1-H4, same thresholds,
same promotion rule. The v1 confirmation numbers are not re-scored.
