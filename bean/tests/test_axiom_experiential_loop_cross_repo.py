"""Closed QCDSM learning loop against a real AXIOM checkout (synthetic data only).

Experience -> evaluation -> retained judgment -> human-approved adjustment ->
changed later decisions -> contradiction -> challenge -> rollback. Includes a
success, a failure, a misleading correlation, insufficient evidence, a
confounded trial, an LLM-discovered office intervention and a held-out
comparison against frozen and memoryless baselines.

The "world" (true effects) is synthetic and stated below. It is used to
generate measurements and to score held-out decisions; BEAN never reads it.
"""
import json
import os
import random
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from bean.learning.transfer_gate import evaluate_transfer
from bean.learning.transfer_holdout import audit_transfer
from bean.memory.store import get_store, init_store
from bean.tests.qcdsm_synthetic import counts, week_ends

ABSENCE = {"name": "absence_rate", "numerator": "absent_headcount", "denominator": "scheduled_headcount",
           "desired_direction": "decrease"}
LATE_ECR = {"name": "late_ecr_rate", "numerator": "late_ecr_count", "denominator": "ecr_count",
            "desired_direction": "decrease"}
# Synthetic world truth: the potluck lowers day-shift absence by 7 points, does nothing on nights,
# and its effect has faded by the second year; the raffle does nothing anywhere.
TRUE_POTLUCK = {"day": -0.07, "night": 0.0}
VALUE_PER_ABSENCE, TRIAL_COST, WEEKS = 300.0, 370.0, 12


@unittest.skipUnless(find_spec("superforge") is not None, "AXIOM checkout required (cross-repo CI)")
class AxiomExperientialLoop(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.environ["AXIOM_DATA_DIR"] = str(Path(self.temp.name) / "axiom")
        from superforge.app import create_app
        from superforge.modules import learning, qcdsm_learning
        from bean.integration.axiom_experience import AxiomExperienceLoop
        create_app({"TESTING": True})
        init_store(str(Path(self.temp.name) / "bean.sqlite3"))
        self.learning, self.q = learning, qcdsm_learning
        self.loop = AxiomExperienceLoop(actor="bean")

    def tearDown(self):
        get_store().close()
        os.environ.pop("AXIOM_DATA_DIR", None)
        self.temp.cleanup()

    # --- synthetic operations in AXIOM -----------------------------------
    def seed(self, dept, metric, first, n, scheduled, rate, key):
        for row in counts(key, week_ends(first, n), scheduled, rate):
            self.q.record_department_metric(dept, metric["denominator"], row["period_end"], row["denominator"],
                                            unit="count", source="timeclock", actor="synthetic")
            self.q.record_department_metric(dept, metric["numerator"], row["period_end"], row["numerator"],
                                            unit="count", source="timeclock", actor="synthetic")

    def run_trial(self, key, dept, label, context, *, base, follow, metric=ABSENCE, first=0, n_follow=12,
                  control_follow=None, scheduled=200, basis_value=VALUE_PER_ABSENCE, controls=5, concurrent=None):
        comps = [f"{key}-C{j}" for j in range(controls)]
        self.seed(dept, metric, first, 12, scheduled, lambda i: base, f"{key}:t:b")
        self.seed(dept, metric, first + 12, n_follow, scheduled, lambda i: follow, f"{key}:t:f")
        for c in comps:
            self.seed(c, metric, first, 12, scheduled, lambda i: base, f"{key}:{c}:b")
            self.seed(c, metric, first + 12, 12, scheduled,
                      lambda i: control_follow if control_follow is not None else base, f"{key}:{c}:f")
        weeks = week_ends(first, 24)
        pid = self.learning.propose(title=f"Trial {label}", problem_statement=f"{metric['name']} in {dept}",
                                    proposed_change=label, target_module="leadership", evidence=[],
                                    validation_plan="12+12 weeks with comparisons", rollback_plan="Stop")
        self.learning.review(pid, decision="approve_human", reviewer="synthetic-manager", notes="Measured trial approved")
        self.q.plan_intervention(pid, trial_key=key, department=dept, intervention_label=label, description=label,
                                 hypothesis=f"{label} may improve {metric['name']}", predicted_outcomes=[metric],
                                 comparison_departments=comps, baseline=(weeks[0], weeks[11]),
                                 followup=(weeks[12], weeks[23]), actor="synthetic-manager", context=context)
        if concurrent:
            cpid = self.learning.propose(title=concurrent, problem_statement="p", proposed_change=concurrent,
                                         target_module="leadership", evidence=[], validation_plan="v", rollback_plan="r")
            self.learning.review(cpid, decision="approve_human", reviewer="synthetic-manager", notes="ok")
            self.q.plan_intervention(cpid, trial_key=key + "-concurrent", department=dept, intervention_label=concurrent,
                                     description=concurrent, hypothesis="h", predicted_outcomes=[metric],
                                     comparison_departments=[comps[0]], baseline=(weeks[0], weeks[11]),
                                     followup=(weeks[13], weeks[20]), actor="synthetic-manager")
        self.q.record_intervention_execution(key, actor="synthetic-manager", actual_direct_cost=250.0, labor_hours=4.0,
                                             labor_rate=30.0, participation_count=scheduled * 3 // 4, eligible_count=scheduled)
        self.q.set_economic_basis(key, {metric["numerator"]: {"value_per_unit": basis_value, "unit": "event",
                                                              "source": "synthetic estimator rate", "hours_per_unit": 8.0}},
                                  actor="synthetic-estimator")
        return self.loop.evaluate_trial(key)

    def approve(self, pid):
        self.learning.review(pid, decision="approve_human", reviewer="synthetic-planner", notes="Qualified finding")

    def decide(self, context, cutoff=None, propose=False, dept="X"):
        return self.loop.recommend(department=dept, metric=ABSENCE, context=context, up_to_link_id=cutoff, propose=propose)

    # --- the loop ----------------------------------------------------------
    def test_closed_learning_loop(self):
        frozen_empty = self.loop.ledger.latest_link_id()

        # 1. Success: day-shift potluck. Evaluated, priced, and proposed as a forecast adjustment.
        w1 = self.run_trial("W1", "WELD-day", "voluntary potluck", {"shift": "day"}, base=0.13, follow=0.06)
        self.assertEqual(w1["evaluation"]["verdict"], "supported")
        econ = w1["evaluation"]["economics"]
        self.assertEqual(econ["state"], "computed")
        self.assertGreater(econ["roi"], 0)
        self.assertEqual(len(w1["proposals"]), 1)
        as_of = week_ends(0, 24)[-1]
        before = self.q.effective_capacity("WELD-day", nominal_hours=1600, as_of=as_of)
        self.assertIsNone(before["adjusted_hours"])  # a finding changes nothing until a person approves it
        self.approve(w1["proposals"][0])
        # A 24-week baseline is half pre-potluck: only that half is adjusted.
        after = self.q.effective_capacity("WELD-day", nominal_hours=1600, as_of=as_of, lookback_periods=24)
        self.assertGreater(after["adjusted_hours"], after["baseline_hours"])
        self.assertEqual(after["adjustments"][0]["baseline_share_adjusted"], 0.5)
        lead = self.q.forecast_lead_time("WELD-day", work_hours=6000, nominal_hours_per_day=320, as_of=as_of,
                                         lookback_periods=24)
        self.assertLess(lead["adjusted"]["days"], lead["baseline"]["days"])
        # The default 8-week baseline is measured entirely after the potluck began: it already contains the
        # improvement, so the finding is not applied again.
        recent = self.q.effective_capacity("WELD-day", nominal_hours=1600, as_of=as_of)
        self.assertIsNone(recent["adjusted_hours"])
        self.assertIn("already reflects", recent["declined"][0]["reason"])

        after_w1 = self.loop.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "day"})

        # 2. Failure: the same intervention on nights does nothing.
        before_night = self.loop.ledger.latest_link_id()
        n1 = self.run_trial("N1", "MACH-night", "voluntary potluck", {"shift": "night"}, base=0.15, follow=0.15)
        self.assertEqual(n1["evaluation"]["verdict"], "no_detectable_effect")
        self.assertEqual(n1["proposals"], [])

        # 3. Misleading correlation: absence fell everywhere (season), so the raffle gets no credit.
        r1 = self.run_trial("R1", "PACK-day", "attendance raffle", {"shift": "day"}, base=0.13, follow=0.07,
                            control_follow=0.07)
        m = r1["evaluation"]["metrics"][0]
        self.assertLess(m["treated_change"], -0.04)
        self.assertEqual(r1["evaluation"]["verdict"], "no_detectable_effect")
        self.assertEqual(r1["proposals"], [])

        # 4. Insufficient evidence: two follow-up weeks cannot adjust any forecast.
        q1 = self.run_trial("Q1", "QA-day", "voluntary potluck", {"shift": "day"}, base=0.13, follow=0.06, n_follow=2)
        self.assertEqual(q1["evaluation"]["verdict"], "insufficient_evidence")
        self.assertEqual(q1["proposals"], [])
        after_q1 = self.loop.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "day"})
        self.assertEqual(after_q1["decision"], after_w1["decision"])  # weak evidence changes nothing
        self.assertEqual(after_q1["expected_effect"], after_w1["expected_effect"])
        self.assertIn({"trial_key": "Q1", "verdict": "insufficient_evidence",
                       "why_not_used": "confounded or inconclusive: retained, never counted"}, after_q1["set_aside"])

        # 5. Competing explanation: an overtime cap ran at the same time in the same department.
        f1 = self.run_trial("F1", "FAB-day", "flexible start times", {"shift": "day"}, base=0.13, follow=0.06,
                            concurrent="overtime cap")
        self.assertEqual(f1["evaluation"]["verdict"], "confounded")
        self.assertEqual(f1["proposals"], [])

        # 6. Unconventional, LLM-proposed office intervention, tested like any other.
        from bean.learning.hypothesis_discovery import discover
        from bean.tests.test_experiential_judgment import ScriptedAdapter
        found = discover(ScriptedAdapter(json.dumps({"hypotheses": [{
            "intervention": "monthly shared lunch between drafting and engineering",
            "metric_numerator": "late_ecr_count", "metric_denominator": "ecr_count", "desired_direction": "decrease",
            "mechanism": "informal contact might shorten clarification loops",
            "falsification": "late share unchanged relative to other office teams"}]})),
            {"department": "ENG-A", "metric": "late_ecr_rate", "context": {"function": "office"}}, self.loop.ledger,
            metric_name_for=lambda n, d: "late_ecr_rate")
        self.assertEqual(found["accepted"][0]["action_permission"], "forbidden_for_action")
        e1 = self.run_trial("E1", "ENG-A", found["accepted"][0]["intervention"], {"function": "office"},
                            metric=LATE_ECR, base=0.30, follow=0.15, scheduled=60, basis_value=120.0)
        self.assertEqual(e1["evaluation"]["verdict"], "supported")
        self.assertEqual(e1["proposals"], [])  # not a capacity metric: retained as experience, no forecast change
        office = self.loop.recommend(department="ENG-B", metric=LATE_ECR, context={"function": "office"}, propose=False)
        self.assertEqual(office["choice_decision"], "recommend")

        # 7. Retained experience changes later decisions (and frozen snapshots show what it would have said).
        day = self.decide({"shift": "day"}, propose=True, dept="MOLD-day")
        self.assertEqual((day["choice"], day["choice_decision"]), ("voluntary potluck", "recommend"))
        options = {o["label"]: o for o in day["options"]}
        basis = options["voluntary potluck"]["basis"]  # which prior outcome, and why it applies here
        self.assertEqual([(b["trial_key"], b["applies_because"]) for b in basis], [("W1", {"shift": "day"})])
        self.assertIn({"trial_key": "N1", "verdict": "no_detectable_effect", "why_not_used": "different context"},
                      options["voluntary potluck"]["set_aside"])
        self.assertEqual(options["attendance raffle"]["decision"], "do_not_recommend")
        filed = json.loads(self._proposal(day["proposal_id"])["evidence_json"])[0]
        self.assertEqual(filed["successes"], ["W1"])
        self.assertEqual(set(filed["failures"]), {"N1"})
        self.assertEqual(set(filed["inconclusive"]), {"Q1"})
        self.assertEqual(filed["basis"][0]["applies_because"], {"shift": "day"})  # visible to the approver
        self.assertEqual(self.decide({"shift": "day"}, cutoff=frozen_empty)["choice_decision"], "no_recommendation")
        night = self.decide({"shift": "night"})
        self.assertIsNone(night["choice"])
        self.assertEqual(next(o for o in night["options"] if o["label"] == "voluntary potluck")["decision"], "do_not_recommend")
        self.assertEqual(self.decide({"shift": "night"}, cutoff=before_night)["choice_decision"], "pilot_with_measurement")

        # 8. Held-out comparison: the experienced policy against frozen and memoryless baselines.
        audit = self._held_out_audit(before_night)
        self.assertTrue(audit["passed"], audit["advantages"])
        self.assertGreater(audit["means"]["experienced"], audit["means"]["frozen"])

        # 9. The world changes: a second-year repeat finds nothing. BEAN challenges its own adjustment.
        w3 = self.run_trial("W3", "WELD-day", "voluntary potluck", {"shift": "day"}, base=0.13, follow=0.13, first=24)
        self.assertEqual(w3["evaluation"]["verdict"], "no_detectable_effect")
        conflict = w3["memory"][0]["conflict_id"]
        self.assertIsNotNone(conflict)
        self.assertEqual(len(w3["challenges"]), 1)
        self.assertEqual(w3["challenges"][0]["decision"], "BLOCK")
        rollback = w3["proposals"][0]
        self.assertEqual(json.loads(self._proposal(rollback)["proposed_change"])["proposal_id"], w1["proposals"][0])
        self.assertIsNotNone(self.q.effective_capacity("WELD-day", nominal_hours=1600, as_of=as_of,
                                                       lookback_periods=24)["adjusted_hours"])
        self.learning.review(w1["proposals"][0], decision="rollback", reviewer="synthetic-planner",
                             notes=f"Contradicted by W3 ({conflict})")
        self.assertIsNone(self.q.effective_capacity("WELD-day", nominal_hours=1600, as_of=as_of,
                                                    lookback_periods=24)["adjusted_hours"])
        self.assertNotEqual(self.decide({"shift": "day"})["choice_decision"], "recommend")
        recalled = self.loop.ledger.recall("voluntary potluck", "absence_rate", {"shift": "day"})
        self.assertEqual({x["trial_key"] for x in recalled["supporting"]}, {"W1"})  # the success is kept
        self.assertEqual({x["trial_key"] for x in recalled["contradicting"]}, {"N1", "W3"})

    def _proposal(self, pid):
        from superforge.db import db
        with db() as con:
            return dict(con.execute("SELECT * FROM learning_proposals WHERE proposal_id=?", (pid,)).fetchone())

    def _held_out_audit(self, frozen_cutoff):
        depts = {f"P{i}": s for i, s in enumerate(["day", "night", "day", "night"])}
        held = {f"H{i}": s for i, s in enumerate(["day", "night", "day", "night", "day", "night"])}
        shifts = {**depts, **held}
        baseline_absence = {"day": 0.11, "night": 0.15}
        rng = random.Random("grammar-matched")
        coin = {d: rng.random() < 0.5 for d in shifts}
        decisions = {
            "experienced": lambda d: self.decide({"shift": shifts[d]})["choice"] == "voluntary potluck",
            "frozen": lambda d: self.decide({"shift": shifts[d]}, cutoff=frozen_cutoff)["choice"] == "voluntary potluck",
            "no_memory": lambda d: False,
            "grammar_matched": lambda d: coin[d],
            "strong": lambda d: baseline_absence[shifts[d]] > 0.12,  # rule of thumb: act where absence is high
        }

        def reward(policy, dept):  # realized net benefit in the synthetic world, 50 people, 12 weeks
            if not decisions[policy](dept):
                return 0.0
            return -TRUE_POTLUCK[shifts[dept]] * 50 * WEEKS * VALUE_PER_ABSENCE - TRIAL_COST

        selection = evaluate_transfer(retained="experienced", alternative="frozen", probe_ids=list(depts), reward=reward)
        self.assertEqual(selection["selected"], "experienced")
        return audit_transfer(selection=selection, holdout_ids=list(held), reward=reward,
                              controls={"frozen": "frozen", "no_memory": "no_memory",
                                        "grammar_matched": "grammar_matched", "strong": "strong"})


if __name__ == "__main__":
    unittest.main()
