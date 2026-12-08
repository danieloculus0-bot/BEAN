# Development Pass II handoff (2026-12-08): consolidation, experiential growth, ecosystem integration

Continues Pass I (PRs #583–#587). Everything below was executed in this pass; numbers come from runs,
not expectations. Synthetic data only.

```text
BEAN CONTEXT ACK v1
Task: consolidate #583-#587; connect the portfolio as a toolbox; mounting-plate acceptance A/B; multi-tool
      experiential workflows with controls; PM Tracker constraints; RFIs with LLM drafting under guard
Existing systems checked: BEAN main 16cc234 (after #588); PR heads #583 734bb5e, #584 26081cc, #585 369e32e,
      #586 c2b3e94, #587 d678e49 and their exact-head CI; AXIOM 5e5f3be; EZ-CAM ea3666f; EZstimate c8f3bf3 and
      db5c8b8; EZ-FEA 544498b; EZ-CAD main 078b31b and claude/capability-contract 0f3b26a; EZ-FAIR main 345d750
      and co/axiom-capability-contract-20261205 1338068; PM-Tracker main c68302f; EZ-PPAP ff5d1f5; EZ-Office d4ffb07
Confirmed assets to reuse: ExperienceCycle (SpongeTD, LearningRuntime, ExperienceBank, transfer gate, held-out
      audit, Contradiction Court, scored checkpoints); ToolRegistry/register_ecosystem_tools; AXIOM learning
      proposals, EZ Methods, quality records; LLMAdapterBase; existing capability manifests on companion branches
Ledger/scoreboard reviewed: research/learning_ledger.jsonl 0001-0009; persistent_ledger branch NOT CHECKED
Current evidence: local full suite (final count in section 1) with every program on PYTHONPATH; exact-head CI
      NOT RUN (nothing pushed, see Blockers)
Unknowns/conflicts: confidentiality policy repository could not be read in this session; EZstimate's two
      companion branches both define package `ezstimate` (resolved by a clean merge, below)
Minimum proposed change: registry fix; 4 integration modules; 1 lab; 1 cycle extension (unreachable tools,
      abstention); tests; workflow; docs; 1 ledger entry; companion manifest for PM Tracker
Runtime/behavior-policy changes: ExperienceCycle never selects an unreachable tool and abstains rather than
      use one its learned values say will fail; behavior with every tool available is unchanged
```

## 1. Consolidation

Branch `claude/pass2-consolidation` = `main` (16cc234) + #587 (which carries #584 → #585 → #586) + #583.
Both merges were clean. With the pinned ecosystem the consolidated branch passed 1,762 tests / 128 skipped
before any new work, and 1,791 / 128 after it (final tree, independent-review fixes included) (`test_html_browser.py` excluded: Playwright timeout in
this sandbox, as in Pass I).

Exact-head CI for the existing heads (read from GitHub): #584's full matrix green (two publish jobs skipped);
#583's matrix green except `optional-live-nemotron-and-public-web` (a live network job); #585, #586 and #587
closed-loop workflows green on Ubuntu and Windows. Those runs certify those heads, not this merge.

**Recommended merge order** (keeps each PR's own review): #584 → #585 → #586 → #587 → #583, then this branch
on top. Or review this branch alone as the consolidation, and close #583–#587 as included, keeping their
branches and failure records.

### Companion ecosystem commits prepared locally (not pushed)

| Repo | Commit | What | Tests |
| --- | --- | --- | --- |
| EZstimate | `b85d991` | merge of `claude/pdf-to-production-cam` and `co/axiom-capability-contract-20261205`; both define `ezstimate`, so CI could not have both on the path | 96 passed |
| EZ-CAD | `1fc0aa8` | merge of `main` and `claude/capability-contract` (the manifest) | capability + regeneration tests 8 passed |
| EZ-FAIR | `1d3f37d` | merge of `main` and `co/axiom-capability-contract-20261205` | capability test passed (Python 3.12 with tkinter) |
| PM-Tracker | `185c5b7` | new branch `claude/pm-capability-manifest`: read-only `equipment_status` | 12 passed, in either test order |

The new workflow `bean-manufacturing-acceptance.yml` pins these four commits. It cannot fetch them until
they are pushed; repin to each repo's `main` once they merge.

## 2. What BEAN can now execute, learn and transfer

**Execute (through manifests, read-only):** EZ-CAD (27 operations incl. `inspect`, `verify`), EZ-CAM (5),
EZ-FEA (1), EZstimate (`quantity_breaks`), EZ-FAIR (`extract_candidates`, in-process or over its CLI
transport) and PM Tracker (`equipment_status`): 36 tools. AXIOM and EZ Methods through the AXIOM adapter.

**Registry defect fixed:** it looked for `ezstimate.agent` and `ez_fair.agent`, which exist nowhere, and so
reported both programs as lacking manifests they have.

**Acceptance (mounting plate):** A → reviewed package; B → traceable RFI and nothing built on a guess;
recut carries the original failure; losses counted once. See [MANUFACTURING_ACCEPTANCE.md](MANUFACTURING_ACCEPTANCE.md).

**Learn and transfer:** see [MULTI_TOOL_WORKFLOW_LAB.md](MULTI_TOOL_WORKFLOW_LAB.md). A lesson learned on curve
length is certified on drilled-plate volume workflows and refused on undeclared geometry. A clarification
lesson learned on tap notes is certified on CAD-referenced pockets. One refusal is overturned by 20 in-family
episodes; the re-audit beats controls that, by construction, all "always ask", so it certifies a learned
response to a state bit a person designed, not a discovered distinction. With EZ-CAD unreachable BEAN
declines exactly the tasks its cheap estimate would fail; on what it answers, it is no more accurate than no memory.

## 3. Unavailable or unqualified

| Capability | State |
| --- | --- |
| EZ-PPAP | repository holds a roadmap only; nothing callable |
| EZ-Office | browser JavaScript; no headless manifest |
| CAM programs for laser, drilling, tapping | EZ-CAM reports facing-only toolpaths |
| FAIR form generation, shipping, PDM | not exposed by any manifest |
| AXIOM `quality_links` | no API; NCR-to-recut link lives in BEAN's package history |
| Live LLM drafting | guarded path tested with a scripted adapter only |
| Real PDFs, scanned or multi-page drawings, assemblies, GD&T | not tested |
| BEAN-discovered state abstractions | not shown; every state mapping is written by a person |

## 4. Findings in other programs (for their maintainers)

- **EZ-FAIR:** drops `4X TAP THRU` entirely; reads `1/4-20 UNC-2B` as a fraction with CALIPER tooling; splits
  `.010-.020` into two ±.005 dimensions; imports `tkinter` at module level, so headless extraction fails on
  interpreters without Tk.
- **PM Tracker:** the dashboard schedules from seeded *Last Completed* values as if work were done, and treats
  Fail-marked completions as done (Pass/Fail is not stored in the database); app-entered and imported
  completions cannot be told apart; `app.py` collides by name with EZ-FAIR/EZ-FEA's `app.py` when programs
  share an interpreter (the new manifest loads it by path).
- **EZstimate:** no drill or tap process; priced as machining minutes.
- **EZ-FAIR requirements** pin PyMuPDF, but extraction also needs pdfplumber; `camelot-py` requires pypdf < 6.

## 5. Independent review

A separate agent that had not seen the work reviewed the full diff before publication. It confirmed that
behavior with every tool available is unchanged and found no confidential data or double-counted losses. It
found 12 defects and several claims stronger than the receipts. Fixed, with tests (`ReviewerFindings`, the
new unit tests): the PO/drawing-mismatch crash; an open RFI no longer lets a package read as ready; hole notes
modeled; unrecognized notes kept and asked about; routing blocked when PM Tracker is unreachable; no-frequency
and unconfirmed PM no longer count as verified; the guard ignores hash digits and catches thread series and
number words; package "support" must come from the document the note references, with a matching count;
learn-mode abstention; CLI transport failures no longer abort registration; and documentation numbers
corrected to the receipts. Left as-is and documented: the guard still misses paraphrased values (a person
reviews every RFI) and rejects harmless number words; Pass/Fail matching is by calendar date; losses with
different event IDs for one cause are not reconciled.

## 6. Regressions, failed attempts, concerns

- No regressions in the BEAN suite. One design flaw of this pass was found and corrected before results were
  reported (action order on the clarification lesson; see the lab doc). Two bugs were found and fixed
  (duplicate-dimension merge in the drawing review; invalid overlapping holes in the generator).
- Concern: transfer rejection semantics. A lesson that only *ties* an untrained default is refused, and the
  safe default is used, even when the safe default is worse. With conservative action order this did not
  bite, but it will in spaces whose untrained default happens to be right. Left unchanged; flagged.
- Concern: frozen and no-memory controls still coincide (empty Q tables).

## 7. Blockers

- **Publication blocked:** the authoritative confidentiality policy (`Proprietary-and-Confidential`) could not
  be opened in this session (attach request denied). Per AGENTS.md, nothing was pushed, no PR was opened and
  no companion branch was published. All work is committed locally and ready to push once the policy is
  verified.
- Exact-head CI therefore not run for this branch.

**Status: BLOCKED (publication) / READY FOR REVIEW (content), pending confidentiality verification.**

## 8. Follow-up (same day): items worked after the handoff

| Repo | Branch / commit | What | Tests |
| --- | --- | --- | --- |
| EZ-CAM | `claude/drill-tap-planning` `2d499ca` (on `ea3666f`) | `plan_holes`: drilling (G81, or G83 peck past 3 x D) and rigid tapping (G84, feed = RPM x pitch) as review-required process-plan operations; breakout, edge-distance, overlap and thread-engagement checks; review-only listing without spindle start; never assumes a thread or cutting data | 77 passed (`test_desktop_stock_export.py` needs tkinter, excluded as before) |
| PM-Tracker | `claude/pm-failed-and-baseline-status` `00403d6` (on `claude/pm-capability-manifest`) | additive, idempotent migration adds `result`/`source` to completions; imports keep Pass/Fail; a failed PM no longer resets the schedule and reads LAST PM FAILED / PM FAILED (never CLEAR) with a dashboard count; seeded dates labeled "baseline, not a logged completion" | 18 passed, either order |
| BEAN | this branch | toolbox now 37 operations; package workflow calls `ez-cam.plan_holes` (new `cam_holes` step; blocked when site cutting data is missing); thread major diameter and pitch derived from the drawing designation only | acceptance 14 passed |

**EZ-FAIR deliberately not changed.** Its `docs/PYTHON_BASELINE.md` (owner-confirmed, 2026-12-02) says the 15
baseline modules change only with isolated validation and owner approval, and lists the rolled-back behaviors
whose tests are left failing on purpose. Tested on two synthetic drawings: the shared tolerance state those tests
describe does leak, but the final limits are recomputed per drawing, so no output changed. BEAN's drawing review
still catches EZ-FAIR's thread, tap and range errors downstream. Proposed for owner decision, not implemented:
wire the existing `engineering_characteristics._thread_features` into the headless path, add incomplete-tap
detection, and merge range notes.

## 9. State discovery (BEAN-LESSON-0011)

`bean/learning/state_refinement.py` and `bean/evaluation/state_discovery_lab.py`: when a lesson can't separate
cases, BEAN proposes state features from its own tool receipts, selects one by experience and certifies it on
fresh tasks. It uses a paired lower bound against the best constant action and checks for forgetting on the
source family. On 6 of 6 seeds it found the exact distinction a person added in BEAN-LESSON-0010; a
shuffled-outcome null certified 0 of 6. Two failed iterations are kept. See [STATE_DISCOVERY_LAB.md](STATE_DISCOVERY_LAB.md).

**Open issue found by this lab:** `ExperienceCycle.transfer` accepted policies fitted to coin-flip outcomes on
2 of 6 null runs. In spaces where no-memory and the safe default are the same action, it never compares against
the other constant action. The fix (a best-constant control) changes several `information-sufficiency` acceptances
from the multi-tool lab. It also needs a decision about rejection semantics: today a rejection falls back to the
safe default even when that is worse than both the lesson and the best constant. Not changed in this pass.

Full suite: 1,797 passed, 128 skipped.
