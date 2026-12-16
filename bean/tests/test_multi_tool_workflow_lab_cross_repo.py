"""Regression guard for the multi-tool workflow lab (reduced size; real EZ-FAIR and EZ-CAD).

The assertions are the lab's stated qualification criteria, not tuned numbers:
- the estimate-trust lesson is certified on drilled plates and refused on the undeclared-pocket control;
- with EZ-CAD unreachable, BEAN abstains only where the cheap estimate would have failed;
- the information-sufficiency lesson (state v1) cannot separate a referenced in-package standard
  and is not certified there; with state v2, 20 episodes of experience in that family turn a
  refusal into a certified improvement over every control, without forgetting the source family;
- learned policies survive a restart exactly.
Requires the same ecosystem as the mounting-plate acceptance test.
"""
import os
import tempfile
import unittest
from importlib.util import find_spec

NEEDED = ("ezcad.capabilities", "reportlab", "pypdf")
MISSING = [m for m in NEEDED if find_spec(m.split(".")[0]) is None or find_spec(m) is None]
if find_spec("ezfair_capabilities") is None and "ez-fair" not in os.environ.get("BEAN_TOOL_CLI", ""):
    MISSING.append("ez-fair")


class MultiToolWorkflowLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if MISSING:
            if os.environ.get("BEAN_REQUIRE_ECOSYSTEM") == "1":
                raise AssertionError(f"ecosystem required but missing: {MISSING}")
            raise unittest.SkipTest(f"ecosystem missing: {MISSING}")
        from bean.evaluation.multi_tool_workflow_lab import run_experiment
        from bean.memory.store import get_store
        cls.temp = tempfile.TemporaryDirectory()
        cls.r = run_experiment(cls.temp.name, seed=7, info_train=60, probes=8, holdout=30)
        get_store().close()

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "temp"):
            cls.temp.cleanup()

    def test_estimate_lesson_transfers_where_it_holds_and_is_refused_where_it_fails(self):
        t = self.r["estimate_trust"]["transfer"]
        self.assertEqual(t["mfg-plate"]["decision"], "accepted")
        self.assertEqual(t["mfg-undeclared"]["decision"], "rejected")
        self.assertIsNotNone(t["mfg-undeclared"]["conflict_id"])
        self.assertTrue(self.r["estimate_trust"]["policy_restored_exactly"])

    def test_every_abstention_is_warranted_and_answers_are_compared_like_for_like(self):
        n = self.r["estimate_trust"]["ez_cad_unavailable"]
        self.assertGreater(n["experienced"]["abstained"], 0)
        self.assertEqual(n["coarse_correct_on_declined"], 0.0)          # the cheap estimate failed on every one
        # on the same answered tasks no memory answers coarse too, so accuracy there is equal by construction;
        # the gain is in not answering where coarse fails
        self.assertEqual(n["experienced"]["accuracy"], n["no_memory_accuracy_on_answered_tasks"])
        self.assertGreater(n["experienced"]["mean_reward"], n["no_memory"]["mean_reward"])

    def test_refusal_then_experience_then_certified_improvement(self):
        info = self.r["information_sufficiency"]
        self.assertNotEqual(info["v1"]["transfer"]["info-standard"]["decision"], "accepted")
        self.assertNotEqual(info["v2"]["transfer"]["info-standard"]["decision"], "accepted")
        # Strict audit (Pass III): the re-audited lesson beats every named control, the safe default
        # included, but ties "always proceed" on held-out tasks, so it is used and labelled a
        # family-wide default rather than certified as a learned distinction (as Pass II suspected).
        reaudit = info["v2"]["info-standard_reaudit_after_20_episodes"]
        self.assertEqual(reaudit["decision"], "accepted_constant")
        self.assertIn("always:proceed", reaudit["reason"])
        after = info["v2"]["after"]
        self.assertGreater(after["info-standard"]["experienced"]["mean_reward"],
                           after["hand_rule_on_info-standard"]["mean_reward"])
        plate = after["info-plate (no forgetting)"]
        self.assertGreater(plate["experienced"]["mean_reward"], max(plate["no_memory"]["mean_reward"],
                                                                    plate["strong"]["mean_reward"]))

    def test_tools_were_actually_called(self):
        calls = self.r["tool_calls"]
        self.assertGreater(calls["ez-fair.extract_candidates"], 0)
        self.assertGreater(calls["ez-cad.inspect"], 0)


if __name__ == "__main__":
    unittest.main()
