"""One synthetic job through the whole AXIOM ecosystem, with BEAN learning between quotes.

Requires real checkouts of AXIOM (superforge), EZ-CAM (ezcam) and EZstimate
(ezstimate) on PYTHONPATH; CI pins each. All data is synthetic. The shop's
"truth" (setups take 1.5x the standard; overtime precedes absence and lateness)
is stated here, used only to generate measurements, and never read by BEAN.

Steps carried on one job, part and drawing checksum:
 1 drawing + RFQ   2 EZ CAM plan   3 EZ Methods routing   4 EZstimate estimate
 5 morale-aware risk-adjusted quote   6 capacity-aware schedule   7 production actuals
 8 inspection + NCR   9 actual profitability   10 BEAN evaluation -> better second quote
then: human rejection, contradiction -> challenge -> rollback.
"""
import hashlib
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from importlib.util import find_spec
from pathlib import Path

from bean.memory.store import get_store, init_store

READY = all(find_spec(m) is not None for m in ("superforge", "ezcam", "ezstimate"))
DRAWING = hashlib.sha256(b"synthetic drawing SYN-200 rev B").hexdigest()
GEOMETRY = hashlib.sha256(b"synthetic STEP SYN-200 rev B").hexdigest()
RATE = 1.5           # $/min, synthetic
PREMIUM = 22.0       # overtime premium $/h, synthetic
MATERIAL = 18.0      # $/piece, synthetic
QTY = 12
TRUE_SETUP_FACTOR = 1.5   # synthetic world truth, year one
SETUP_STANDARD_FACING = 20


def weeks(start, n):
    d = date.fromisoformat(start)
    return [(d + timedelta(days=7 * i)).isoformat() for i in range(n)]


@unittest.skipUnless(READY, "AXIOM, EZ-CAM and EZstimate checkouts required (cross-repo CI)")
class UniversalWalkthrough(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.environ["AXIOM_DATA_DIR"] = str(Path(self.temp.name) / "axiom")
        from superforge.app import create_app
        from superforge.integrations import ezcam_process_plan as cam
        from superforge.modules import learning, learning_adapters as la, learning_contract as lc, qcdsm_learning as q
        from bean.integration.axiom_experience import AxiomExperienceLoop
        create_app({"TESTING": True})
        init_store(str(Path(self.temp.name) / "bean.sqlite3"))
        self.cam, self.learning, self.la, self.lc, self.q = cam, learning, la, lc, q
        self.loop = AxiomExperienceLoop(actor="bean")
        self._department_history()

    def tearDown(self):
        get_store().close()
        os.environ.pop("AXIOM_DATA_DIR", None)
        self.temp.cleanup()

    # --- synthetic shop ----------------------------------------------------
    def _department_history(self):
        """16 weeks of MILL department aggregates: overtime climbs, then absence, defects and lateness follow."""
        overtime = [20, 22, 21, 20, 23, 30, 38, 45, 52, 58, 60, 62, 64, 65, 66, 66]
        for i, end in enumerate(weeks("2026-01-05", 16)):
            prev = overtime[i - 1] if i else overtime[0]
            absent = round(1 + prev / 20)                      # follows last week's overtime
            rows = {"scheduled_headcount": 20, "overtime_hours": overtime[i], "absent_headcount": absent,
                    "pieces_inspected": 400, "defect_count": round(4 + overtime[i] / 6),
                    "operations_completed": 50, "late_operations": round(absent * 1.8)}
            for name, value in rows.items():
                self.q.record_department_metric("MILL", name, end, value, unit="count", source="timeclock", actor="synthetic")

    def rfq(self, job_number):
        from superforge.db import db
        with db() as con:
            part = con.execute("SELECT id FROM parts WHERE part_number='SYN-200'").fetchone()
            part = part[0] if part else con.execute("INSERT INTO parts(part_number,revision) VALUES('SYN-200','B')").lastrowid
            doc = con.execute("SELECT id FROM documents WHERE sha256=?", (DRAWING,)).fetchone()
            doc = doc[0] if doc else con.execute(
                "INSERT INTO documents(document_number,title,revision,status,part_id,sha256) "
                "VALUES('DWG-SYN-200','SYN-200 bracket','B','released',?,?)", (part, DRAWING)).lastrowid
            job = con.execute("INSERT INTO jobs(job_number,part_id,quantity,due_date) VALUES(?,?,?,?)",
                              (job_number, part, QTY, "2026-05-15")).lastrowid
            con.execute("UPDATE documents SET job_id=COALESCE(job_id,?) WHERE id=?", (job, doc))
        from superforge.modules.ez_methods import create_method_plan
        plan = create_method_plan({"job_number": job_number, "part_number": "SYN-200", "revision": "B", "quantity": QTY,
                                   "required_date": "2026-05-15", "job_id": job, "part_id": part}, actor="synthetic-planner")
        with db() as con:
            con.execute("INSERT INTO ezm_sources(plan_id,source_type,document_number,revision,location,note) "
                        "VALUES(?,'CONTROLLED_DRAWING','DWG-SYN-200','B','vault://DWG-SYN-200/B',?)",
                        (plan, json.dumps({"sha256": DRAWING})))
        return {"job": job, "part": part, "doc": doc, "plan": plan, "job_number": job_number}

    def cam_plan(self):
        from ezcam.contracts import build_facing_process_plan, manual_operation
        from ezcam.core import Setup, Tool, plan_facing
        extra = [manual_operation("OP20", 20, "S1", "drill", "MILL", cycle_min=2.0, setup_min=25.0),
                 manual_operation("OP30", 30, "S1", "pocket", "MILL", cycle_min=4.0, setup_min=30.0),
                 manual_operation("OP40", 40, "S1", "profile", "MILL", cycle_min=3.0, setup_min=20.0)]
        return build_facing_process_plan(plan_facing(Setup(60, 40, 0.5), Tool(), GEOMETRY), part_number="SYN-200",
                                         revision="B", drawing={"record_id": "DWG-SYN-200", "file_version_id": "v2",
                                                                "release_package_number": "RP-SYN-200-B", "sha256": DRAWING},
                                         extra_operations=extra)

    def quote_args(self, rfq):
        return dict(job_number=rfq["job_number"], part_id=rfq["part"], drawing_document_id=rfq["doc"], drawing_sha256=DRAWING,
                    method_plan_id=rfq["plan"], quantity=QTY, labor_rate_per_min={"MILL": RATE}, material_each=MATERIAL,
                    scrap_rate_baseline=0.02, margin_pct=25, setup_estimates={"10": SETUP_STANDARD_FACING},
                    nominal_hours_per_day={"MILL": 1.0}, overtime_premium_per_hour=PREMIUM, standards_as_of="2026-01-01",
                    actor="synthetic-estimator")

    def produce(self, quote_number, day, *, setup_factor, scrap=0):
        """Run the job's operations with the synthetic truth; scrap is found at the last operation."""
        from superforge.modules.production_actuals import record_production_event as ev
        from superforge.db import db
        quote = self.la.quote(quote_number)
        ncr_ids = []
        clock = f"{day}T07:00:00"
        t = date.fromisoformat(day)
        minute = 7 * 60
        ops = [ln for ln in quote["lines"] if ln["line"].startswith("OP")]
        for i, line in enumerate(ops):
            op_id = int(line["predictions"][0].rsplit(":", 1)[1])
            setup = round(line["setup_min"]["baseline"] * setup_factor)
            run_each = line["run_min_each"]["baseline"] * 1.1
            def at(m):
                return f"{t.isoformat()}T{m // 60:02d}:{m % 60:02d}:00Z"
            ev(op_id, "setup_start", occurred_at=at(minute), actor="synthetic-operator")
            minute += setup
            ev(op_id, "setup_end", occurred_at=at(minute), actor="synthetic-operator")
            ev(op_id, "run_start", occurred_at=at(minute), actor="synthetic-operator")
            minute += round(run_each * QTY)
            ev(op_id, "run_end", occurred_at=at(minute), actor="synthetic-operator")
            last = i == len(ops) - 1
            if last and scrap:
                with db() as con:
                    job_id = con.execute("SELECT id FROM jobs WHERE job_number=?", (quote["job_number"],)).fetchone()[0]
                    ncr_ids.append(con.execute(
                        "INSERT INTO quality_records(record_type,record_number,job_id,description,quantity_affected,disposition,status) "
                        "VALUES('NCR',?,?,'Synthetic: pocket wall under minimum',?,'scrap','open')",
                        (f"NCR-{quote['job_number']}", job_id, scrap)).lastrowid)
            ev(op_id, "complete", occurred_at=at(minute), actor="synthetic-operator",
               quantity_good=QTY - (scrap if last else 0), quantity_scrap=scrap if last else None)
            minute += 10
            if minute > 15 * 60:
                t += timedelta(days=1)
                minute = 7 * 60
        return ncr_ids

    def inspect(self, job_id, ncr_ids, number):
        from superforge.db import db
        with db() as con:
            return con.execute("INSERT INTO inspections(inspection_number,job_id,quality_record_id,inspection_type,result,status,inspector) "
                               "VALUES(?,?,?,'final',?,'complete','synthetic-inspector')",
                               (number, job_id, ncr_ids[0] if ncr_ids else None, "nonconforming" if ncr_ids else "pass")).lastrowid

    def approve(self, pid, who="synthetic-estimator"):
        self.learning.review(pid, decision="approve_human", reviewer=who, notes="Reviewed the plain explanation and evidence")

    def first_job(self):
        r1 = self.rfq("JOB-DEMO-200")                                                    # 1 drawing + RFQ
        plan = self.cam_plan()                                                           # 2 EZ CAM
        self.assertEqual(plan["sources"]["drawing"]["sha256"], DRAWING)
        cid = self.cam.import_ezcam_process_plan(plan, method_plan_id=r1["plan"], actor="synthetic-planner")["cam_plan_id"]
        for op in plan["operations"]:                                                    # 3 EZ Methods
            self.cam.review_cam_operation(cid, op["operation_id"], decision="accept", actor="synthetic-planner")
        self.assertEqual(self.cam.adopt_cam_plan(cid, scheduled_date="2026-04-27", actor="synthetic-planner")["status"], "adopted")
        from ezstimate.cam_route import estimate_cam_plan                               # 4 EZstimate
        est = estimate_cam_plan(plan, quantity=QTY, material_each=MATERIAL, rates={"machining": {"rate_per_unit": RATE}})
        self.assertEqual(est["cam_plan_content_sha256"], plan["content_sha256"])
        quote = self.la.risk_adjusted_quote(quote_number="Q-DEMO-200-1", as_of="2026-04-27", due_date="2026-05-01",
                                            **self.quote_args(r1))                       # 5 quote
        run_cost = sum(ln["run_min_each"]["baseline"] * QTY * RATE for ln in quote["lines"] if ln["line"].startswith("OP"))
        self.assertAlmostEqual(run_cost, float(est["estimate"]["routing_cost_each"]) * QTY, delta=0.5)  # one estimate, two views
        sched = self.la.schedule_job("Q-DEMO-200-1", start="2026-04-27", nominal_hours_per_day={"MILL": 1.0},
                                     actor="synthetic-planner")                          # 6 schedule
        ncr = self.produce("Q-DEMO-200-1", "2026-04-28", setup_factor=TRUE_SETUP_FACTOR, scrap=2)   # 7 production
        insp = self.inspect(r1["job"], ncr, "INSP-DEMO-200")                             # 8 inspection + NCR
        result = self.la.close_job_outcomes("Q-DEMO-200-1", recorded_on="2026-05-01", actor="synthetic",
                                            overtime_hours_actual=2.0, overtime_premium_per_hour=PREMIUM,
                                            labor_rate_per_min={"MILL": RATE}, material_each_actual=MATERIAL,
                                            quality_record_ids=ncr)                      # 9 profitability
        return r1, plan, quote, sched, result, insp

    # --- the walkthrough ----------------------------------------------------
    def test_one_job_through_the_ecosystem_improves_the_next_quote(self):
        r1, plan, quote, sched, result, insp = self.first_job()
        cap = quote["capacity"]["MILL"]
        self.assertGreater(cap["absence_rate_used"], 0.1)          # recent morale conditions reduce effective capacity
        self.assertGreater(cap["shortfall_hours"], 0)               # and are priced once, as overtime premium
        self.assertEqual(quote["what_bean_changed"], [])            # nothing learned yet
        self.assertEqual(result["variance_check"], 0)
        self.assertLess(result["actual_profit"], result["quoted_profit"])
        self.assertEqual({result["job_number"], result["drawing_sha256"]}, {"JOB-DEMO-200", DRAWING})

        # The same job's passport shows the drawing, the quote, the inspection, the NCR and every prediction.
        from superforge.modules.job_passport import get_job_passport
        passport = get_job_passport(r1["job"])
        self.assertEqual(passport["linked"]["documents"][0]["sha256"], DRAWING)
        self.assertEqual(passport["part_references"]["quotes"][0]["quote_number"], "Q-DEMO-200-1")
        self.assertEqual(passport["linked"]["quality"][0]["record_number"], "NCR-JOB-DEMO-200")
        learning_rows = passport["linked"]["learning"]
        self.assertTrue(all(row["status"] == "closed" for row in learning_rows))
        self.assertEqual(len(learning_rows), 4 * 2 + 4)  # setup+run per op, scrap, overtime, job cost, lead days

        # 10. BEAN evaluates every segment the job touched.
        setup = self.loop.evaluate_calibration_segment("production", "setup_min", {"work_center": "MILL"}, as_of="2026-05-01")
        self.assertEqual(setup["action"], "proposed calibration")
        self.assertAlmostEqual(setup["evaluation"]["estimate"], TRUE_SETUP_FACTOR, delta=0.05)
        runs = self.loop.evaluate_calibration_segment("production", "run_min_each", {"work_center": "MILL", "process": "pocket"},
                                                      as_of="2026-05-01")
        self.assertEqual(runs["evaluation"]["verdict"], "insufficient_evidence")   # one observation is not experience
        scrap = self.loop.evaluate_calibration_segment("quality", "scrap_rate", {"work_center": "MILL"}, as_of="2026-05-01")
        self.assertEqual(scrap["proposals"], [])

        # Cross-domain, Morale first: lateness is traced back through absence to overtime; the job loss is not re-added.
        investigation = self.loop.investigate_department("MILL", start="2026-01-05", end="2026-04-20",
                                                         deteriorated="late_rate", job_variance=result["variance_by_line"])
        self.assertTrue(investigation["chains"][0]["morale_rooted"])
        self.assertEqual(investigation["chains"][0]["path"][0], "overtime_per_head")
        self.assertEqual(investigation["loss_attribution"]["attributed_total"],
                         round(result["actual_cost"] - result["quoted_cost"], 2))
        self.assertIn("association", investigation["evidence_kind"])

        # A person reads the plain explanation and approves.
        explained = self.lc.explain_finding(setup["proposals"][0])
        self.assertIn("ran 50% over the standard on 4 recent operations across 1 job", explained["what_bean_learned"])
        self.assertIn("Multiply the standard by 1.5", explained["recommendation"])
        self.approve(setup["proposals"][0])

        # Second quote, repeat order of the same part and drawing revision.
        r2 = self.rfq("JOB-DEMO-201")
        self.la.copy_routing(r1["plan"], r2["plan"], scheduled_date="2026-05-04", actor="synthetic-planner")
        quote2 = self.la.risk_adjusted_quote(quote_number="Q-DEMO-201-1", as_of="2026-05-04", due_date="2026-05-08",
                                             **self.quote_args(r2))
        self.assertEqual({c["proposal_id"] for c in quote2["what_bean_changed"]}, {setup["proposals"][0]})
        self.assertEqual(quote2["drawing_sha256"], DRAWING)
        ncr2 = self.produce("Q-DEMO-201-1", "2026-05-05", setup_factor=TRUE_SETUP_FACTOR, scrap=2)
        result2 = self.la.close_job_outcomes("Q-DEMO-201-1", recorded_on="2026-05-08", actor="synthetic",
                                             overtime_hours_actual=2.0, overtime_premium_per_hour=PREMIUM,
                                             labor_rate_per_min={"MILL": RATE}, material_each_actual=MATERIAL,
                                             quality_record_ids=ncr2)

        def setup_error(qn):
            from superforge.db import db
            with db() as con:
                rows = con.execute("SELECT adjusted_value, actual_value FROM decision_predictions WHERE prediction_key LIKE ?",
                                   (f"{qn}:production:setup_min:%",)).fetchall()
            return sum(abs(a - p) for p, a in rows) / len(rows)

        self.assertLess(setup_error("Q-DEMO-201-1"), 0.2 * setup_error("Q-DEMO-200-1"))   # the experience helped
        profit_miss_1 = abs(result["quoted_profit"] - result["actual_profit"])
        profit_miss_2 = abs(result2["quoted_profit"] - result2["actual_profit"])
        self.assertLess(profit_miss_2, profit_miss_1)

        # Year two: setups improved to the standard. BEAN challenges its own calibration.
        r3 = self.rfq("JOB-DEMO-202")
        self.la.copy_routing(r1["plan"], r3["plan"], scheduled_date="2026-06-01", actor="synthetic-planner")
        self.la.risk_adjusted_quote(quote_number="Q-DEMO-202-1", as_of="2026-06-01", due_date="2026-06-05", **self.quote_args(r3))
        self.produce("Q-DEMO-202-1", "2026-06-02", setup_factor=1.0)
        self.la.close_job_outcomes("Q-DEMO-202-1", recorded_on="2026-06-05", actor="synthetic", overtime_hours_actual=0.0,
                                   overtime_premium_per_hour=PREMIUM, labor_rate_per_min={"MILL": RATE},
                                   material_each_actual=MATERIAL, quality_record_ids=[])
        challenged = self.loop.evaluate_calibration_segment("production", "setup_min", {"work_center": "MILL"}, as_of="2026-06-05")
        self.assertEqual(challenged["action"], "challenged and proposed rollback")
        self.assertEqual(challenged["challenges"][0]["decision"], "BLOCK")
        self.assertEqual(challenged["evaluation"]["since"], self.lc.calibrations_for(
            "production", "setup_min", {"work_center": "MILL"}, as_of="2026-06-05")["applied"][0]["learned_through"])
        self.learning.review(setup["proposals"][0], decision="rollback", reviewer="synthetic-estimator", notes="Setups improved")
        r4 = self.rfq("JOB-DEMO-203")
        self.la.copy_routing(r1["plan"], r4["plan"], scheduled_date="2026-06-08", actor="synthetic-planner")
        quote4 = self.la.risk_adjusted_quote(quote_number="Q-DEMO-203-1", as_of="2026-06-08", due_date="2026-06-12",
                                             **self.quote_args(r4))
        self.assertEqual(quote4["what_bean_changed"], [])
        history = self.loop.ledger.calibration_history(setup["evaluation"]["segment_key"])
        self.assertEqual([h["polarity"] for h in history], ["supports", "contradicts"])  # both lessons kept

    def test_human_rejection_is_respected_and_not_re_proposed(self):
        self.first_job()
        first = self.loop.evaluate_calibration_segment("production", "setup_min", {"work_center": "MILL"}, as_of="2026-05-01")
        self.learning.review(first["proposals"][0], decision="reject", reviewer="synthetic-estimator",
                             notes="Those setups included a one-off fixture rebuild")
        self.loop.ledger.conn.execute("DELETE FROM speculative_evidence_links WHERE source_id=?",
                                      (first["evaluation"]["evaluation_sha256"],))  # force re-evaluation of identical evidence
        self.loop.ledger.conn.commit()
        again = self.loop.evaluate_calibration_segment("production", "setup_min", {"work_center": "MILL"}, as_of="2026-05-01")
        self.assertEqual(again["action"], "not re-proposed: a person already declined this exact evidence")
        r2 = self.rfq("JOB-DEMO-201")
        from superforge.db import db
        with db() as con:
            plan1 = con.execute("SELECT id FROM ezm_method_plans WHERE job_number='JOB-DEMO-200'").fetchone()[0]
        self.la.copy_routing(plan1, r2["plan"], scheduled_date="2026-05-04", actor="synthetic-planner")
        quote = self.la.risk_adjusted_quote(quote_number="Q-DEMO-201-1", as_of="2026-05-04", due_date="2026-05-08",
                                            **self.quote_args(r2))
        self.assertEqual(quote["what_bean_changed"], [])


if __name__ == "__main__":
    unittest.main()
