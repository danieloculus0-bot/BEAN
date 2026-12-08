# Founding manufacturing acceptance — step 1: the synthetic mounting plate

**Status:** executable acceptance tests, synthetic data, local runs green; exact-head CI pending (see the
[Development Pass II handoff](DEVELOPMENT_PASS_II_HANDOFF.md)). Not deployed. Not a released package.

AXIOM's founding objective is turning incoming PDFs and controlled records into one interconnected
manufacturing package. This is the first executable step: one synthetic purchase order and drawing,
carried through every program that can do its part, with the same job, part, revision and drawing hash.

Run it: `python -m unittest bean.tests.test_mounting_plate_acceptance_cross_repo -v` with the
ecosystem on `PYTHONPATH` (see the workflow `bean-manufacturing-acceptance.yml` for the pins).
Code: `bean/integration/manufacturing_package.py`, `drawing_review.py`, `engineering_rfi.py`,
`maintenance_constraints.py`. Fixtures: `bean/tests/manufacturing_fixtures.py`, all invented.

## Plate A: complete drawing (`4X 1/4-20 UNC-2B THRU`)

| Step | Program | What happened | Label |
| --- | --- | --- | --- |
| Intake | BEAN | PO and drawing hashed; history carried | done |
| Drawing extraction | **EZ-FAIR** `extract_candidates` (real PDF parse) | 7 candidate characteristics | done |
| Drawing review | BEAN (`pypdf` text pass, independent of EZ-FAIR's parser) | 7 traceable requirements; **2 extractor errors caught** (below) | done |
| Geometry | **EZ-CAD** `verify` | Plate built from reviewed requirements; volume and bounds match BEAN's closed-form reference | done |
| Drill and tap | **EZ-CAM** `plan_holes` | Review-required drill (G81) and rigid-tap (G84, feed = RPM x pitch) operations for the reviewed pattern: #7 tap drill, `1/4-20 UNC-2B`, 75.4% thread engagement, breakout/edge/overlap checks, review-only listing. Cutting data comes from the site; with none configured the step is blocked | done |
| Laser | **EZ-CAM** `capability_status` | Laser time is a manual-assumption estimate; the nesting program is a person's job | **manual** |
| Maintenance | **PM Tracker** `equipment_status` | Evidence class read for every machine | done |
| Routing | BEAN + **AXIOM** EZ Methods `create_method_plan` | Drill to DRL-2, not DRL-1 (baseline-only PM); tap to TAP-2, not TAP-1 (last PM failed) | done |
| Estimate | **EZstimate** `quantity_breaks` | Draft at explicit synthetic rates; `sell_each` equals an independent hand calculation to the cent | done |
| Inspection plan | BEAN | Thread checked with a GO/NO-GO gauge (EZ-FAIR proposed a caliper); edge break as one range | done |
| FAIR report | EZ-FAIR | Extraction only is exposed; the form is completed in its desktop app | **manual** |
| PPAP | — | EZ-PPAP holds a roadmap only; no callable program | **unavailable** |
| Shipping / PDM | — | No manifest (ForgeVault not connected) | **unavailable** |

State: `package_ready_for_review`. Release: *not released — every package needs human review.*

### What the review caught in EZ-FAIR's extraction

1. **Thread measured with a caliper.** EZ-FAIR read `4X 1/4-20 UNC-2B THRU` as the fraction `1/4` with
   CALIPER tooling. BEAN's inspection plan uses a GO/NO-GO thread gauge and records the correction.
2. **A range parsed as two toleranced dimensions.** `BREAK ALL EDGES .010-.020` became `.010 ±.005` and
   `.020 ±.005`. BEAN keeps it as one range check.
3. (Plate B) **A requirement silently dropped.** `4X TAP THRU` produced *no* characteristic, so it would
   have been missing from the inspection plan entirely.

These are findings about EZ-FAIR's current extractor, reported here for its maintainers.

## Plate B: incomplete tap note (`4X TAP THRU`)

BEAN stops at clarification. Nothing downstream proceeds on a guessed thread:

- `REQ-01 "4X TAP THRU"` is reported as missing thread size, pitch/series and class.
- An RFI is drafted on the **approved controlled letterhead** (its content hash must match its approval
  record; a tampered letterhead falls back to `DRAFT: NOT ON CONTROLLED LETTERHEAD`). It cites the
  requirement text, page, drawing hash, part, revision and PO; lists the blocked steps; and proposes a
  value **only** when another package document states it (then it cites that document and still asks
  for confirmation). With no basis it says so and proposes nothing.
- An LLM may draft the cover note. A draft that introduces a thread designation, number, specification token,
  thread series or number word not present in the evidence packet (hash digits never count) is rejected and the
  deterministic text is used; the rejection is recorded. Paraphrased values are not caught, and harmless number
  words ("one detail") are rejected too; a person reviews every RFI before it is sent. (Tested with scripted
  adapters; no live model ran in this pass.)
- The RFI is filed as an AXIOM `learning_proposal` (target `engineering`); a person approves sending it.
- CAD, CAM, routing, estimate and inspection steps are `blocked` by `REQ-01`. PM status is read as
  provisional.

State: `awaiting_clarification`.

## Other cases that must stop, not guess

| Case | Result |
| --- | --- |
| PO says rev B, drawing title block says rev A | RFI item `PO-REVISION`; everything downstream blocked |
| A note no grammar understands (`LIGHTENING POCKETS AS SHOWN`) | kept as `unrecognized_note`, asked about, package blocked |
| Any open RFI, even if geometry could be built | CAD, CAM, routing, estimate and inspection blocked |
| PM Tracker unreachable | maintenance `unavailable`; routing blocked; no machine assigned |
| Drilled-only plate (`4X Ø.250 THRU`) | modeled with its holes; drill routed, no tap operation |

## Recut

`recut()` opens a replacement job whose history carries the original package hash, NCR number, the
AXIOM quality record (created through `quality.create_quality_record`), the failed requirement, quantity
and scrap cost. The loss is recorded once in `LossLedger`; a second module citing the same NCR is
attributed, not added. **Gap:** AXIOM has no API for `quality_links`, so the NCR-to-recut link lives in
the package history, not in AXIOM's link table.

## PM Tracker: evidence, not dates

PM Tracker's dashboard schedules from the workbook's seeded *Last Completed* when no completion is
logged, and counts a completion as done even if the workbook's `Pass/Fail` says Fail (that column is not
stored in its database). The new read-only manifest (`pm_capabilities.equipment_status`, companion branch
`claude/pm-capability-manifest`) reports the evidence class per task: `verified_completion` (operator named; logged
result Pass, or no log row), `unconfirmed_result` (no operator, or a blank/unknown result), `failed_completion`,
`baseline_seed`, `none`. BEAN routes only to machines whose PM is verified and
current (a PM with no frequency cannot be current); every other machine needs a person to confirm condition. App-entered and imported completions
share one table and cannot be told apart; the receipt says so.

## Human-designed abstractions still in use

Drawing note grammars (thread designations, tap/finish/material/reference notes), title-block fields,
dimension-role assignment by magnitude (reported as an assumption to confirm), the tap-drill table, the
work-center map and all rates. See `drawing_review.ABSTRACTIONS`.

## Not done

Real customer PDFs; multi-page drawings; GD&T; assemblies; CAM programs for laser, drill and tap; FAIR
form generation; PPAP; shipping; PDM; the UI entry point; a live LLM run.
