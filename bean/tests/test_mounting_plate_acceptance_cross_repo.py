"""Founding acceptance milestone, step 1: a synthetic mounting plate from PDF to manufacturing package.

Plate A (complete drawing) must produce a reviewed package: EZ-FAIR extraction, BEAN review
with the extractor's mistakes caught, EZ-CAD geometry matching an independent closed-form
reference, maintenance-aware routing from PM Tracker, an EZstimate quote, an AXIOM method plan
and an inspection plan. Plate B (tap note without a thread size) must stop at a traceable
request for information filed in AXIOM for human approval, and nothing downstream may proceed
on a guessed thread.

Requires AXIOM, EZ-CAD (capability-contract branch + cadquery), EZ-CAM, EZstimate (capabilities),
PM Tracker (capabilities) on PYTHONPATH, and EZ-FAIR either importable or reachable through
BEAN_TOOL_CLI. Set BEAN_REQUIRE_ECOSYSTEM=1 (CI does) to fail instead of skip when one is missing.
All data is synthetic.
"""
import json
import os
import tempfile
import unittest
from decimal import ROUND_HALF_UP, Decimal
from importlib.util import find_spec
from pathlib import Path

from bean.memory.store import get_store, init_store
from bean.tests import manufacturing_fixtures as fx

MODULES = ("superforge", "ezcad.capabilities", "ezcam.agent", "ezstimate.capabilities", "pm_capabilities",
           "reportlab", "pypdf")


def _missing():
    gone = []
    for m in MODULES:
        try:
            if find_spec(m) is None:
                gone.append(m)
        except ModuleNotFoundError:
            gone.append(m)
    if find_spec("ezfair_capabilities") is None and "ez-fair" not in os.environ.get("BEAN_TOOL_CLI", ""):
        gone.append("ezfair_capabilities (or BEAN_TOOL_CLI ez-fair)")
    return gone


MISSING = _missing()
REQUIRED = os.environ.get("BEAN_REQUIRE_ECOSYSTEM") == "1"


class ScriptedAdapter:
    """Test double for an LLM; returns a fixed cover note."""
    adapter_name, model_name = "scripted", "scripted"

    def __init__(self, note):
        self.note = note
        self.prompts = []

    def complete(self, prompt, context=None):
        self.prompts.append(prompt)
        return {"ok": True, "raw_text": json.dumps({"cover_note": self.note}), "adapter_name": self.adapter_name,
                "model_name": self.model_name}


class Base(unittest.TestCase):
    def setUp(self):
        if MISSING:
            if REQUIRED:
                self.fail(f"ecosystem required but missing: {MISSING}")
            self.skipTest(f"ecosystem checkouts missing: {MISSING}")
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        os.environ["AXIOM_DATA_DIR"] = str(root / "axiom")
        from superforge.app import create_app
        from superforge.modules import ez_methods, learning, quality
        create_app({"TESTING": True})
        init_store(str(root / "bean.sqlite3"))
        self.axiom = {"learning": learning, "ez_methods": ez_methods, "quality": quality}
        from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools
        self.registry = ToolRegistry()
        self.coverage = {r["program"]: r for r in register_ecosystem_tools(self.registry)}
        self.root = root

    def tearDown(self):
        get_store().close()
        os.environ.pop("AXIOM_DATA_DIR", None)
        self.temp.cleanup()

    def site(self, cutting=True, **kw):
        return {"pm_data_dir": str(fx.pm_site(self.root / "pm", **kw)), "as_of": "2026-12-08",
                "work_centers": fx.WORK_CENTERS, "rates": fx.RATES, "quantities": [25, 100],
                **({"cutting_data": fx.CUTTING_DATA} if cutting else {})}

    def run_plate(self, variant, *, site=None, note=None, revision="A", extra_notes=(), po=None, **kw):
        from bean.integration.manufacturing_package import PackageRun
        letterhead, adapter = kw.pop("letterhead", fx.letterhead()), kw.pop("adapter", None)
        pdf = fx.drawing(self.root / f"plate-{variant}-{len(extra_notes)}-{revision}.pdf",
                         note or fx.TAP_NOTES[variant], revision=revision, extra_notes=extra_notes)
        package = {"job_number": f"J-SYN-{variant}", "purchase_order": po or fx.PO, "drawing_pdf": str(pdf), **kw}
        run = PackageRun(package, self.registry, axiom=self.axiom, site=site or self.site(),
                         letterhead=letterhead, adapter=adapter)
        out = run.run()
        return out["receipt"], out["artifacts"], {s["step"]: s for s in out["receipt"]["steps"]}


class PlateA(Base):
    def test_toolbox_reached_through_manifests(self):
        for program in ("ez-fair", "ez-cad", "ez-cam", "ezstimate", "pm-tracker"):
            self.assertEqual(self.coverage[program]["status"], "integrated", self.coverage[program])
        self.assertEqual(self.coverage["ez-ppap"]["status"], "disconnected")

    def test_complete_drawing_becomes_a_reviewed_package(self):
        receipt, art, steps = self.run_plate("A")
        self.assertEqual(receipt["state"], "package_ready_for_review", json.dumps(receipt["summary"]))
        self.assertNotIn("engineering_clarification", steps)
        # extractor mistakes are caught, not passed through
        kinds = {d["kind"] for d in art["drawing_review"]["discrepancies"]}
        self.assertEqual(kinds, {"inspection_method", "range_parsed_as_tolerances"})
        # geometry: EZ-CAD agrees with BEAN's independent closed-form volume
        self.assertTrue(art["cad_geometry"]["verify"]["passed"])
        self.assertEqual(steps["cad_geometry"]["tool"], "ez-cad.verify")
        # routing: never to a baseline-only or failed-PM machine
        ops = {o["process"]: o for o in art["routing"]["operations"]}
        self.assertEqual(ops["drill"]["machine_id"], "DRL-2")
        self.assertEqual(ops["drill"]["passed_over"][0]["state"], "unverified")
        self.assertEqual(ops["tap"]["machine_id"], "TAP-2")
        self.assertEqual(ops["tap"]["passed_over"][0]["state"], "ineligible")
        self.assertIsInstance(art["routing"]["axiom_method_plan_id"], int)
        # estimate: EZstimate's arithmetic matches an independent hand calculation
        q25 = art["estimate"]["quote"]["quotes"][0]
        r = fx.RATES
        D = Decimal
        perimeter = D(str(round(2 * (4.0 + 3.0) * 25.4, 3)))
        routing = (perimeter * D(r["laser_per_mm"]) + D(r["laser_setup"]) / 25
                   + 4 * (D(r["drill_min_per_hole"]) + D(r["tap_min_per_hole"])) * D(r["machining_per_min"])
                   + D(r["machining_setup"]) / 25 + D(r["inspect_min_each"]) * D(r["inspection_per_min"]))
        sell = (D(r["material_each"]) + routing) / (1 - D(r["margin_percent"]) / 100)
        self.assertEqual(q25["sell_each"], str(sell.quantize(D("0.01"), rounding=ROUND_HALF_UP)))
        # inspection plan corrects the extractor's caliper-on-thread proposal
        thread = next(c for c in art["inspection_plan"]["characteristics"] if c["req_id"] == "REQ-01")
        self.assertEqual(thread["method"], "GO/NO-GO thread gauge")
        self.assertEqual(thread["correction"], "inspection_method")
        # drill and tap come from EZ CAM: a valid review-required plan whose geometry matches the drawing
        self.assertEqual(steps["cam_holes"]["status"], "done", steps["cam_holes"])
        cam = art["cam_holes"]["plan"]
        self.assertEqual(cam["status"], "review_required")
        drill, tap = cam["operations"]
        self.assertEqual((drill["process"], tap["process"]), ("drill", "tap"))
        self.assertAlmostEqual(drill["tool"]["diameter_mm"], 0.201 * 25.4)          # #7 tap drill
        self.assertEqual(tap["metrics"]["designation"], "1/4-20 UNC-2B")
        self.assertAlmostEqual(tap["cutting"]["feed_mm_min"] / tap["cutting"]["spindle_rpm"], 1.27, places=3)
        self.assertIn("NEVER RUN THIS FILE ON A CNC MACHINE", art["cam_holes"]["listings"]["OP20"])
        # honest labels for what no program does here
        self.assertEqual(steps["cam_method"]["status"], "manual")
        self.assertEqual(steps["ppap"]["status"], "unavailable")
        self.assertEqual(steps["shipping_and_pdm"]["status"], "unavailable")
        self.assertEqual(receipt["release"], "not released: every package needs human review")

    def test_unverified_tap_machines_block_routing_instead_of_assuming(self):
        receipt, art, steps = self.run_plate("A", site=self.site(tap_machines_verified=False))
        self.assertEqual(steps["routing"]["status"], "blocked")
        tap = next(o for o in art["routing"]["operations"] if o["process"] == "tap")
        self.assertIsNone(tap["machine_id"])
        self.assertEqual(tap["routing"], "needs_human_confirmation")

    def test_recut_carries_the_original_failure_and_counts_the_loss_once(self):
        from bean.integration.maintenance_constraints import LossLedger
        from bean.integration.manufacturing_package import recut
        first, _, _ = self.run_plate("A")
        ledger = LossLedger()
        failure = {"ncr_number": "NCR-SYN-0007", "req_id": "REQ-01", "quantity": 3, "scrap_cost": 61.5,
                   "description": "3 pcs: tapped holes fail GO gauge (synthetic)"}
        replacement = recut(first, failure=failure, ledger=ledger, axiom=self.axiom, new_job_number="J-SYN-A-R1")
        # a second module citing the same event does not add to the total
        again = ledger.record(event_id="NCR-SYN-0007", amount=61.5, category="scrap", module="cost_reconciliation")
        self.assertFalse(again["counted"])
        self.assertEqual(ledger.total(), 61.5)
        self.assertEqual(again["cited_by"], ["quality", "cost_reconciliation"])
        from superforge.db import db
        with db() as con:
            ncr = con.execute("SELECT record_number, quantity_affected FROM quality_records WHERE id=?",
                              (replacement["axiom_quality_record_id"],)).fetchone()
        self.assertEqual(tuple(ncr), ("NCR-SYN-0007", 3))
        second, _, _ = self.run_plate("A", history=replacement["history"])
        self.assertEqual(second["history"][0]["kind"], "recut_of")
        self.assertEqual(second["history"][0]["package_sha256"], first["package_sha256"])
        self.assertEqual(second["history"][0]["scrap_cost"], 61.5)


class ReviewerFindings(Base):
    """Cases an independent review found unhandled; each must stop or stay honest, never crash or guess."""

    def test_po_revision_mismatch_becomes_an_rfi(self):
        receipt, art, steps = self.run_plate("A", revision="B")
        self.assertEqual(receipt["state"], "awaiting_clarification")
        self.assertEqual(art["engineering_clarification"]["items"][0]["req_id"], "PO-REVISION")

    def test_unrecognized_note_blocks_the_package_instead_of_vanishing(self):
        receipt, art, steps = self.run_plate("A", extra_notes=("LIGHTENING POCKETS AS SHOWN",))
        self.assertEqual(receipt["state"], "awaiting_clarification")
        item = art["engineering_clarification"]["items"][0]
        self.assertEqual(item["drawing_text"], "LIGHTENING POCKETS AS SHOWN")
        self.assertEqual(steps["cad_geometry"]["status"], "blocked")
        self.assertEqual(steps["estimate"]["status"], "blocked")

    def test_drilled_plate_is_modeled_with_its_holes_and_no_tapping(self):
        receipt, art, steps = self.run_plate("A", note="4X Ø.250 THRU")
        self.assertEqual(receipt["state"], "package_ready_for_review", receipt["summary"])
        holes = [f for f in art["cad_geometry"]["model"]["features"] if f["type"] == "hole"]
        self.assertEqual(len(holes), 4)
        self.assertAlmostEqual(holes[0]["diameter"], 0.25 * 25.4)
        processes = [o["process"] for o in art["routing"]["operations"]]
        self.assertIn("drill", processes)
        self.assertNotIn("tap", processes)

    def test_without_site_cutting_data_holes_are_not_programmed(self):
        receipt, art, steps = self.run_plate("A", site=self.site(cutting=False))
        self.assertEqual(steps["cam_holes"]["status"], "blocked")
        self.assertEqual(steps["cam_holes"]["blocked_by"], ["site cutting data not configured"])

    def test_drilled_only_plate_gets_a_drill_plan_and_no_tap(self):
        receipt, art, steps = self.run_plate("A", note="4X Ø.250 THRU")
        self.assertEqual([op["process"] for op in art["cam_holes"]["plan"]["operations"]], ["drill"])

    def test_without_pm_tracker_nothing_is_routed_on_trust(self):
        self.registry.tools.pop("pm-tracker.equipment_status")
        receipt, art, steps = self.run_plate("A")
        self.assertEqual(steps["maintenance_constraints"]["status"], "unavailable")
        self.assertEqual(steps["routing"]["status"], "blocked")
        self.assertTrue(all(o["machine_id"] is None for o in art["routing"]["operations"]))


class PlateB(Base):
    def test_incomplete_tap_note_stops_at_a_traceable_rfi(self):
        receipt, art, steps = self.run_plate("B")
        self.assertEqual(receipt["state"], "awaiting_clarification")
        review = art["drawing_review"]
        self.assertIn("unextracted_requirement", {d["kind"] for d in review["discrepancies"]})
        rfi = art["engineering_clarification"]
        item = rfi["items"][0]
        self.assertEqual((item["req_id"], item["drawing_text"]), ("REQ-01", "4X TAP THRU"))
        self.assertEqual(rfi["drawing_sha256"], receipt["drawing_sha256"])
        self.assertIn("thread size", item["question"])
        self.assertIsNone(item["proposed_resolution"]["basis"])
        self.assertEqual(rfi["letterhead"]["status"], "controlled")
        text = art["rfi_text"]
        self.assertNotRegex(text, r"\d+/\d+-\d+|UNC|UNF|M\d")       # no thread was invented
        for name in ("cad_geometry", "cam_method", "routing", "estimate", "inspection_plan"):
            self.assertEqual(steps[name]["status"], "blocked", name)
            self.assertEqual(steps[name]["blocked_by"], ["REQ-01"])
        self.assertTrue(art["maintenance_constraints"]["provisional"])
        # filed for a person, then approved by one
        from superforge.db import db
        with db() as con:
            row = con.execute("SELECT status, target_module FROM learning_proposals WHERE proposal_id=?",
                              (rfi["axiom_proposal_id"],)).fetchone()
        self.assertEqual(tuple(row), ("proposed", "engineering"))
        self.axiom["learning"].review(rfi["axiom_proposal_id"], decision="approve_human", reviewer="Engineer (synthetic)",
                                      notes="Send to customer")

    def test_llm_draft_is_used_only_when_it_invents_nothing(self):
        bad = ScriptedAdapter("Please confirm the holes are 1/4-20 UNC-2B, which is typical for this plate.")
        _, art, _ = self.run_plate("B", adapter=bad)
        rfi = art["engineering_clarification"]
        self.assertFalse(rfi["llm_draft"]["used"])
        self.assertTrue(any("1/4-20 UNC" in token for token in rfi["llm_draft"]["invented"]), rfi["llm_draft"])
        self.assertNotIn("1/4-20", art["rfi_text"])
        good = ScriptedAdapter("We need a detail on the tapped holes before we plan this part; the affected work "
                               "is on hold.")
        _, art, _ = self.run_plate("B", adapter=good)
        self.assertTrue(art["engineering_clarification"]["llm_draft"]["used"])
        self.assertIn("on hold", art["rfi_text"])
        # Known, accepted false positive: number words are refused even when harmless ("one detail").
        # The cost is falling back to the deterministic text, never sending an unchecked value.
        harmless = ScriptedAdapter("We need one detail on the tapped holes; the affected work is on hold.")
        _, art, _ = self.run_plate("B", adapter=harmless)
        self.assertEqual(art["engineering_clarification"]["llm_draft"]["invented"], ["ONE"])

    def test_package_evidence_is_cited_but_still_confirmed(self):
        texts = {"PO-SYN-4471 notes": "Line 1: plate per drawing\nCustomer email: tapped holes 4X 1/4-20 UNC-2B"}
        receipt, art, steps = self.run_plate("B", package_texts=texts)
        res = art["engineering_clarification"]["items"][0]["proposed_resolution"]
        self.assertEqual(res["basis"], "package document")
        self.assertEqual(res["citations"][0]["document"], "PO-SYN-4471 notes")
        self.assertEqual(receipt["state"], "awaiting_clarification")   # still asked, still on hold

    def test_tampered_letterhead_falls_back_to_unbranded_draft(self):
        from dataclasses import replace
        forged = replace(fx.letterhead(), organization="Somebody Else Inc.")
        _, art, _ = self.run_plate("B", letterhead=forged)
        self.assertEqual(art["engineering_clarification"]["letterhead"]["status"], "draft_unbranded")
        self.assertTrue(art["rfi_text"].startswith("DRAFT: NOT ON CONTROLLED LETTERHEAD"))


if __name__ == "__main__":
    unittest.main()
