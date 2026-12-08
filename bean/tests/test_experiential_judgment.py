"""Experience ledger and LLM discovery on BEAN's existing stores (synthetic, no AXIOM needed)."""
import json
import tempfile
import unittest
from pathlib import Path

from bean.learning.experiential_judgment import ExperienceLedger, hypothesis_id
from bean.learning.hypothesis_discovery import discover
from bean.learning.intervention_evaluation import evaluate
from bean.memory.store import get_store, init_store
from bean.reasoning.llm_adapter import LLMAdapterBase
from bean.tests.qcdsm_synthetic import ABSENCE_BASIS, packet, windowed

CONTROLS = ("ASSY", "PAINT", "SHIP", "MOLD", "PRESS")


def trial(key, dept, label, shift, base, follow, n_follow=12, control_follow=None):
    comps = {f"{d}-{shift}": windowed(f"c:{key}:{d}", 200, base, control_follow if control_follow is not None else base)
             for d in CONTROLS}
    return evaluate(packet(trial_key=key, department=dept, label=label, context={"shift": shift},
                           treated=windowed(f"t:{key}", 200, base, follow, n_follow=n_follow), comparisons=comps,
                           basis=ABSENCE_BASIS))


class ScriptedAdapter(LLMAdapterBase):
    """Test double standing in for a live model: returns fixed text so the discovery path is reproducible."""
    adapter_name = "scripted-test-double"
    model_name = "none"

    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    def complete(self, prompt, context=None):
        self.prompts.append((prompt, context))
        return {"ok": True, "raw_text": self.payload, "model_name": self.model_name}


class ExperienceLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        init_store(str(Path(self.temp.name) / "bean.sqlite3"))
        self.ledger = ExperienceLedger()

    def tearDown(self):
        get_store().close()
        self.temp.cleanup()

    def test_success_in_one_context_earns_only_a_pilot_elsewhere(self):
        self.ledger.record_evaluation(trial("W1", "WELD-day", "voluntary potluck", "day", 0.13, 0.06))
        day = self.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "day"})
        night = self.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "night"})
        self.assertEqual(day["decision"], "recommend")
        self.assertLess(day["expected_effect"]["interval_95"][1], 0)
        self.assertEqual(night["decision"], "pilot_with_measurement")
        self.assertIn("untested", night["reason"])

    def test_failure_in_matching_context_changes_the_decision_and_is_kept(self):
        self.ledger.record_evaluation(trial("W1", "WELD-day", "voluntary potluck", "day", 0.13, 0.06))
        before = self.ledger.latest_link_id()
        self.ledger.record_evaluation(trial("N1", "MACH-night", "voluntary potluck", "night", 0.14, 0.14))
        self.assertEqual(self.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "night"})["decision"],
                         "do_not_recommend")
        frozen = self.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "night"}, up_to_link_id=before)
        self.assertEqual(frozen["decision"], "pilot_with_measurement")  # what BEAN would have said before the failure
        recalled = self.ledger.recall("voluntary potluck", "absence_rate", {"shift": "night"})
        self.assertEqual([x["trial_key"] for x in recalled["contradicting"]], ["N1"])
        self.assertEqual([x["trial_key"] for x in recalled["supporting"]], ["W1"])  # success retained too

    def test_inconclusive_trials_are_retained_but_never_counted(self):
        self.ledger.record_evaluation(trial("Q1", "QA-day", "voluntary potluck", "day", 0.13, 0.06, n_follow=2))
        c = self.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "day"})
        self.assertEqual(c["decision"], "insufficient_evidence")
        self.assertEqual([x["trial_key"] for x in c["evidence"]["inconclusive"]], ["Q1"])

    def test_replay_is_not_new_experience(self):
        ev = trial("W1", "WELD-day", "voluntary potluck", "day", 0.13, 0.06)
        self.assertFalse(self.ledger.record_evaluation(ev)[0]["duplicate"])
        self.assertTrue(self.ledger.record_evaluation(ev)[0]["duplicate"])
        self.assertEqual(len(self.ledger.recall("voluntary potluck", "absence_rate", {"shift": "day"})["supporting"]), 1)

    def test_contradiction_goes_to_court_and_hypothesis_is_weakened(self):
        self.ledger.record_evaluation(trial("W1", "WELD-day", "voluntary potluck", "day", 0.13, 0.06))
        result = self.ledger.record_evaluation(trial("W2", "WELD-day", "voluntary potluck", "day", 0.13, 0.13))
        conflict = result[0]["conflict_id"]
        self.assertIsNotNone(conflict)
        row = get_store()._conn().execute("SELECT conflict_type, status FROM claim_conflicts WHERE conflict_id=?",
                                          (conflict,)).fetchone()
        self.assertEqual(tuple(row), ("outcome_conflict", "open"))
        verdict = get_store()._conn().execute("SELECT verdict FROM claim_verdicts WHERE conflict_id=?", (conflict,)).fetchone()
        self.assertEqual(verdict[0], "requires_supervisor_review")
        hyp = get_store()._conn().execute("SELECT status FROM speculative_hypotheses WHERE hypothesis_id=?",
                                          (hypothesis_id("voluntary potluck", "absence_rate"),)).fetchone()
        self.assertEqual(hyp[0], "weakened")
        self.assertNotEqual(self.ledger.conclusion("voluntary potluck", "absence_rate", {"shift": "day"})["decision"],
                            "recommend")
        blocked = self.ledger.challenge_adjustment(adjustment_ref="axiom:learning_proposal:demo", revision="r1",
                                                   conflict_id=conflict, summary="Apply demo adjustment")
        self.assertEqual(blocked["decision"], "BLOCK")

    def test_llm_discovers_unconventional_hypotheses_that_cannot_act(self):
        self.ledger.record_evaluation(trial("N1", "MACH-night", "voluntary potluck", "night", 0.14, 0.14))
        payload = json.dumps({"hypotheses": [
            {"intervention": "monthly shared lunch between drafting and engineering", "metric_numerator": "late_ecr_count",
             "metric_denominator": "ecr_count", "desired_direction": "decrease",
             "mechanism": "informal contact might shorten clarification loops on change requests",
             "falsification": "late share unchanged relative to other office teams"},
            {"intervention": "attendance points tightened", "metric_numerator": "absent_headcount",
             "metric_denominator": "scheduled_headcount", "desired_direction": "decrease",
             "mechanism": "this will definitely work", "falsification": "none"},
            {"bad": "shape"}]})
        adapter = ScriptedAdapter(payload)
        result = discover(adapter, {"department": "ENG", "metric": "absence_rate", "context": {"shift": "night"}},
                          self.ledger, metric_name_for=lambda n, d: "late_ecr_rate" if n == "late_ecr_count" else "absence_rate")
        self.assertEqual([a["intervention"] for a in result["accepted"]],
                         ["monthly shared lunch between drafting and engineering"])
        self.assertEqual(len(result["rejected"]), 2)  # certainty language and malformed item
        self.assertEqual(result["recalled_experience"][0]["decision"], "do_not_recommend")
        self.assertIn("do_not_recommend", adapter.prompts[0][0])  # the model saw the recalled failure
        hyp = get_store()._conn().execute("SELECT action_permission, evidence_level, source FROM speculative_hypotheses "
                                          "WHERE hypothesis_id=?", (result["accepted"][0]["hypothesis_id"],)).fetchone()
        self.assertEqual(tuple(hyp)[:2], ("forbidden_for_action", "hypothetical"))
        self.assertTrue(hyp[2].startswith("llm:scripted-test-double"))

    def test_malformed_model_output_is_rejected_not_repaired(self):
        result = discover(ScriptedAdapter("not json"), {"department": "ENG", "metric": "late_ecr_rate", "context": {}},
                          self.ledger)
        self.assertEqual(result["accepted"], [])
        self.assertIn("unparseable", result["rejected"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
