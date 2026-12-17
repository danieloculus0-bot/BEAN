"""PDF-to-manufacturing-package acceptance workflow, run through the programs' own interfaces.

One synthetic job (purchase order + drawing PDF) is carried through every step that has a
callable program, with the same part, revision and drawing hash. Each step leaves a receipt
labeled ``done``, ``blocked`` (with the requirement IDs that block it), ``manual`` (a person
does it; the reason says why) or ``unavailable`` (no program can do it here). Nothing is
reported as done unless a program produced the output in this run.

Programs used (read-only manifest operations through ``ToolRegistry``):
EZ-FAIR ``extract_candidates`` · EZ-CAD ``verify`` · EZ-CAM ``capability_status`` ·
PM Tracker ``equipment_status`` · EZstimate ``quantity_breaks``. AXIOM is called in-process
for the method plan, the RFI approval proposal and NCRs. BEAN supplies the drawing review,
the independent geometry reference, maintenance-aware routing and the inspection plan.

``recut`` opens a replacement job that carries the original failure, NCR and cost forward;
the loss is recorded once.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

from bean.integration.drawing_review import plate_geometry, review
from bean.integration.engineering_rfi import draft_rfi, render_text, submit_for_approval
from bean.integration.maintenance_constraints import LossLedger, machine_eligibility, route_operations

DONE, BLOCKED, MANUAL, UNAVAILABLE = "done", "blocked", "manual", "unavailable"


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class PackageRun:
    def __init__(self, package: dict, registry, *, axiom=None, site: dict, letterhead=None, adapter=None):
        self.package, self.registry, self.axiom, self.site = package, registry, axiom, site
        self.letterhead, self.adapter = letterhead, adapter
        self.steps, self.artifacts = [], {}

    def step(self, name, status, *, tool=None, receipt=None, blocked_by=None, reason=None):
        row = {"step": name, "status": status, "tool": tool, "blocked_by": blocked_by or [], "reason": reason,
               "receipt_sha256": _sha(receipt) if receipt is not None else None}
        self.steps.append(row)
        if receipt is not None:
            self.artifacts[name] = receipt
        return row

    def has(self, tool: str) -> bool:
        return tool in self.registry.tools

    # ---------------------------------------------------------------------------------
    def run(self) -> dict:
        p = self.package
        pdf = Path(p["drawing_pdf"])
        intake = {"job_number": p["job_number"], "purchase_order": p["purchase_order"],
                  "drawing_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                  "history": p.get("history", [])}
        self.step("intake", DONE, receipt=intake)

        if not self.has("ez-fair.extract_candidates"):
            self.step("drawing_extraction", UNAVAILABLE, reason="EZ-FAIR not reachable")
            return self.finish(intake)
        extraction = self.registry.call("ez-fair.extract_candidates", {"pdf_path": str(pdf)})
        self.step("drawing_extraction", DONE, tool="ez-fair.extract_candidates", receipt=extraction)

        reviewed = review(str(pdf), extraction, p["purchase_order"])
        self.step("drawing_review", DONE, tool="bean.drawing_review", receipt=reviewed)
        gaps = {g["req_id"] for g in reviewed["missing_information"]}

        if reviewed["clarification_required"]:
            rfi = draft_rfi(reviewed, p["purchase_order"], package_texts=p.get("package_texts"),
                            letterhead=self.letterhead, adapter=self.adapter, rfi_number=f"RFI-{p['job_number']}")
            proposal = submit_for_approval(rfi, self.axiom["learning"]) if self.axiom else None
            self.artifacts["rfi_text"] = render_text(rfi)
            self.step("engineering_clarification", DONE, tool="bean.engineering_rfi",
                      receipt={**rfi, "axiom_proposal_id": proposal},
                      reason="RFI filed for human approval" if proposal else "RFI drafted; AXIOM not connected")

        geometry = plate_geometry(reviewed)
        if reviewed["clarification_required"] or geometry["status"] == "blocked":
            # An open question blocks everything downstream, even when geometry could be built without
            # the answer: a package must not look ready while an RFI is unanswered.
            blockers = sorted(gaps) or geometry.get("blocked_by", [])
            reason = "; ".join(geometry.get("blocked_by", [])) or "awaiting answers to the open RFI"
            for name in ("cad_geometry", "cam_method", "routing", "estimate", "inspection_plan"):
                self.step(name, BLOCKED, blocked_by=blockers, reason=reason)
            self.maintenance(provisional=True)
            return self.finish(intake, reviewed)

        if self.has("ez-cad.verify"):
            ref = geometry["independent_reference"]
            verified = self.registry.call("ez-cad.verify", {
                "model": geometry["model"],
                "expect": {"volume_mm3": {"value": ref["volume_mm3"], "tolerance": 1e-3},
                           "bounds_mm": {"value": ref["bounds_mm"], "tolerance": 1e-6}}})
            self.step("cad_geometry", DONE if verified["passed"] else BLOCKED, tool="ez-cad.verify",
                      receipt={"verify": verified, "model": geometry["model"], "assumptions": geometry["assumptions"]},
                      reason=None if verified["passed"] else "EZ-CAD geometry disagrees with the independent reference")
        else:
            self.step("cad_geometry", UNAVAILABLE, reason="EZ-CAD not reachable")

        holes = geometry["holes"]
        operations = [{"op": 10, "process": "laser", "length_mm": round(geometry["perimeter_mm"], 3)}]
        if holes:
            operations.append({"op": 20, "process": "drill", "holes": holes["count"], "diameter_in": holes["drill_in"]})
        if holes and holes["thread"]:
            operations.append({"op": 30, "process": "tap", "holes": holes["count"], "thread": holes["thread"]})
        operations += [{"op": 40, "process": "deburr", "note": "break edges per drawing range"},
                       {"op": 50, "process": "inspect"}]
        if self.has("ez-cam.capability_status"):
            cam = self.registry.call("ez-cam.capability_status", {})
            self.step("cam_method", MANUAL, tool="ez-cam.capability_status", receipt=cam,
                      reason="EZ CAM estimates laser time from manual assumptions only; the laser nesting program is "
                             "written by a person.")
        else:
            self.step("cam_method", UNAVAILABLE, reason="EZ-CAM not reachable")
        self.cam_holes(geometry)

        eligibility = self.maintenance()
        if eligibility:
            routed = route_operations(operations, self.site["work_centers"], eligibility)
        else:   # no maintenance evidence at all: nothing is routed to a machine on trust
            routed = [{**op, "machine_id": None, "routing": "needs_human_confirmation",
                       "candidates": [{"machine_id": m, "state": "unverified", "reasons": ["PM Tracker unreachable"]}
                                      for m in self.site["work_centers"].get(op["process"], [])]}
                      for op in operations]
        plan_id = None
        if self.axiom:
            plan_id = self.axiom["ez_methods"].create_method_plan(
                {"job_number": p["job_number"], "part_number": reviewed["title_block"]["part_number"],
                 "revision": reviewed["title_block"]["revision"], "quantity": p["purchase_order"]["quantity"],
                 "required_date": p["purchase_order"].get("required_date", "")}, actor="bean")
        unrouted = [r for r in routed if r.get("routing") not in (None, "eligible")
                    and r["process"] in self.site["work_centers"]]
        self.step("routing", BLOCKED if unrouted else DONE, tool="axiom.ez_methods" if plan_id else None,
                  receipt={"axiom_method_plan_id": plan_id, "operations": routed},
                  blocked_by=[f"op {r['op']} {r['process']}: {r['routing']}" for r in unrouted],
                  reason="machine condition must be confirmed by a person" if unrouted else None)

        self.estimate(geometry)
        self.inspection_plan(reviewed)
        self.step("fair_report", MANUAL, tool="ez-fair.extract_candidates",
                  reason="EZ-FAIR exposes extraction only; the FAIR form is completed in its desktop app")
        self.step("ppap", UNAVAILABLE, reason="EZ-PPAP has no callable program (repository holds a roadmap only)")
        self.step("shipping_and_pdm", UNAVAILABLE,
                  reason="no shipping or PDM manifest in the toolbox (ForgeVault not connected)")
        return self.finish(intake, reviewed)

    # ---------------------------------------------------------------------------------
    def cam_holes(self, geometry: dict):
        """Drill and tap operations from EZ CAM, using the site's own cutting data (never assumed)."""
        holes = geometry["holes"]
        if not holes:
            return
        cutting = self.site.get("cutting_data")
        if not self.has("ez-cam.plan_holes"):
            self.step("cam_holes", MANUAL, reason="this EZ CAM build has no plan_holes; a person programs the holes")
            return
        if not cutting or "drill" not in cutting or (holes["thread"] and "tap" not in cutting):
            self.step("cam_holes", BLOCKED, blocked_by=["site cutting data not configured"],
                      reason="EZ CAM needs the site's drill/tap surface speed and feed; none is assumed")
            return
        model = geometry["model"]
        positions = [{"x_mm": f["x"], "y_mm": f["y"]} for f in model["features"] if f["type"] == "hole"]
        w, h, t = geometry["independent_reference"]["bounds_mm"]
        request = {"part": {"part_number": self.package["purchase_order"]["part_number"],
                            "revision": self.package["purchase_order"]["revision"]},
                   "stock": {"width_mm": w, "height_mm": h, "thickness_mm": t}, "holes": positions,
                   "drill": {**cutting["drill"], "diameter_mm": round(holes["drill_in"] * 25.4, 6)}}
        if holes["thread"]:
            if not holes.get("thread_geometry"):
                self.step("cam_holes", BLOCKED, blocked_by=[holes["req_id"]],
                          reason=f"cannot derive major diameter and pitch from {holes['thread']}")
                return
            request["tap"] = {**cutting["tap"], **holes["thread_geometry"], "designation": holes["thread"]}
        out = self.registry.call("ez-cam.plan_holes", request)
        ops = out["plan"]["operations"]
        passed = all(op["verification"]["passed"] for op in ops)
        self.step("cam_holes", DONE if passed else BLOCKED, tool="ez-cam.plan_holes",
                  receipt={"plan": out["plan"], "listings": out["listings"]},
                  blocked_by=[] if passed else [f for op in ops for f in op["verification"]["findings"]],
                  reason="review-required plan and review-only listings; not a released NC program")

    def maintenance(self, provisional: bool = False):
        if not self.has("pm-tracker.equipment_status"):
            self.step("maintenance_constraints", UNAVAILABLE, reason="PM Tracker not reachable")
            return None
        status = self.registry.call("pm-tracker.equipment_status",
                                    {"data_dir": self.site["pm_data_dir"], "as_of": self.site["as_of"]})
        eligibility = machine_eligibility(status)
        self.step("maintenance_constraints", DONE, tool="pm-tracker.equipment_status",
                  receipt={"eligibility": eligibility, "provisional": provisional})
        return eligibility

    def estimate(self, geometry: dict):
        if not self.has("ezstimate.quantity_breaks"):
            self.step("estimate", UNAVAILABLE, reason="EZstimate not reachable")
            return
        rates = self.site["rates"]
        holes = geometry["holes"]["count"] if geometry["holes"] else 0
        per_hole = Decimal(str(rates["drill_min_per_hole"])) + (
            Decimal(str(rates["tap_min_per_hole"])) if geometry["holes"] and geometry["holes"]["thread"] else 0)
        route = {"material_each": rates["material_each"], "gross_margin_percent": rates["margin_percent"],
                 "operations": [
                     {"process": "laser", "length_mm": round(geometry["perimeter_mm"], 3),
                      "rate_per_unit": rates["laser_per_mm"], "setup_cost": rates["laser_setup"]},
                     {"process": "machining", "minutes": str(holes * per_hole),
                      "rate_per_unit": rates["machining_per_min"], "setup_cost": rates["machining_setup"]},
                     {"process": "inspection", "minutes": rates["inspect_min_each"],
                      "rate_per_unit": rates["inspection_per_min"], "setup_cost": 0}]}
        quote = self.registry.call("ezstimate.quantity_breaks",
                                   {"spec": {"route": route, "quantities": self.site["quantities"]}})
        self.step("estimate", DONE, tool="ezstimate.quantity_breaks", receipt={"route": route, "quote": quote},
                  reason="draft at explicit synthetic rates; drilling and tapping are priced as machining minutes "
                         "because EZstimate has no drill/tap process")

    def inspection_plan(self, reviewed: dict):
        corrections = {d["req_id"]: d for d in reviewed["discrepancies"] if d.get("req_id")}
        plan = []
        for r in reviewed["requirements"]:
            if r["kind"] == "thread":
                plan.append({"req_id": r["req_id"], "characteristic": r["text"], "method": "GO/NO-GO thread gauge",
                             "frequency": "first article, then 1 in 5",
                             "correction": corrections.get(r["req_id"], {}).get("kind")})
            elif r["kind"] == "finish" and "range" in r["details"]:
                lo, hi = r["details"]["range"]
                plan.append({"req_id": r["req_id"], "characteristic": r["text"], "method": "edge-break gauge",
                             "limits": [lo, hi], "correction": corrections.get(r["req_id"], {}).get("kind")})
            elif r["kind"] == "dimension":
                plan.append({"req_id": r["req_id"], "characteristic": r["text"], "method": "caliper",
                             "limits": [r["details"].get("lsl"), r["details"].get("usl")]})
            elif r["kind"] == "material":
                plan.append({"req_id": r["req_id"], "characteristic": r["text"], "method": "material certificate review"})
        self.step("inspection_plan", DONE, tool="bean.manufacturing_package", receipt={"characteristics": plan})

    def finish(self, intake, reviewed=None) -> dict:
        summary = {s: sum(1 for x in self.steps if x["status"] == s) for s in (DONE, BLOCKED, MANUAL, UNAVAILABLE)}
        state = ("awaiting_clarification" if any(x["step"] == "engineering_clarification" for x in self.steps)
                 and any(x["status"] == BLOCKED for x in self.steps)
                 else "blocked" if summary[BLOCKED] else "package_ready_for_review")
        receipt = {"schema": "bean.manufacturing_package.v1", "job_number": self.package["job_number"],
                   "drawing_sha256": intake["drawing_sha256"], "state": state, "summary": summary,
                   "steps": self.steps, "history": intake["history"],
                   "release": "not released: every package needs human review"}
        receipt["package_sha256"] = _sha(receipt)
        return {"receipt": receipt, "artifacts": self.artifacts}


def recut(original: dict, *, failure: dict, ledger: LossLedger, axiom=None, new_job_number: str) -> dict:
    """Open a replacement job that carries the original failure, NCR and costs forward."""
    ncr_id = None
    if axiom:
        ncr_id = axiom["quality"].create_quality_record(
            {"record_type": "NCR", "record_number": failure["ncr_number"], "description": failure["description"],
             "quantity_affected": failure["quantity"], "disposition": "scrap and recut", "severity": "major"},
            actor="bean")
    loss = ledger.record(event_id=failure["ncr_number"], amount=failure["scrap_cost"], category="scrap",
                         module="quality", cause={"job": original["job_number"], "characteristic": failure["req_id"]})
    history = [*original.get("history", []),
               {"kind": "recut_of", "job_number": original["job_number"], "package_sha256": original["package_sha256"],
                "ncr_number": failure["ncr_number"], "axiom_quality_record_id": ncr_id,
                "failed_requirement": failure["req_id"], "description": failure["description"],
                "quantity": failure["quantity"], "scrap_cost": failure["scrap_cost"], "loss_counted": loss["counted"]}]
    return {"job_number": new_job_number, "history": history, "axiom_quality_record_id": ncr_id,
            "note": "AXIOM has no quality_links API yet; the NCR-to-recut link is held in this history"}
