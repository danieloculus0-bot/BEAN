"""Cross-domain transfer through real portfolio tools, and the BEAN <-> AXIOM lesson exchange.

Needs EZ-FEA (ezfea) for the engineering family and AXIOM (superforge) for the
exchange; CI pins both. All tasks and findings are synthetic.
"""
import json
import os
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from bean.evaluation import universal_transfer_lab as lab
from bean.memory.store import get_store, init_store

HAS_FEA = find_spec("ezfea") is not None
HAS_AXIOM = find_spec("superforge") is not None


@unittest.skipUnless(HAS_FEA, "EZ-FEA checkout required (cross-repo CI)")
class UniversalTransferLab(unittest.TestCase):
    def test_lesson_from_drawing_transfers_to_math_and_fea_but_not_to_aliasing(self):
        for seed in (7, 11):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as root:
                try:
                    result = lab.run_experiment(root, seed=seed)
                finally:
                    get_store().close()
                source = result["source_holdout"]
                self.assertGreater(source["experienced"]["mean_reward"], source["strong"]["mean_reward"])
                self.assertGreater(source["experienced"]["mean_reward"], source["no_memory"]["mean_reward"])
                self.assertTrue(result["checkpoint"]["promotable"])
                self.assertEqual(result["transfer"]["math"]["decision"], "accepted")
                self.assertEqual(result["transfer"]["fea"]["decision"], "accepted")
                self.assertEqual(result["transfer"]["periodic"]["decision"], "rejected")
                fea = next(r for r in result["toolbox"] if r["program"] == "ez-fea")
                self.assertEqual(fea["status"], "integrated")
                restart = result["restart"]
                self.assertTrue(restart["policy_restored_exactly"])
                after = restart["after_restart"]
                for family in ("spatial", "math", "fea"):
                    self.assertGreater(after[family]["with_lessons"]["mean_reward"],
                                       after[family]["safe_default"]["mean_reward"], family)
                self.assertGreater(after["periodic"]["with_lessons"]["mean_reward"],
                                   after["periodic"]["ignoring_transfer_decisions"]["mean_reward"])
                self.assertEqual([c["against"] for c in result["open_contradictions"]], ["transfer:periodic"])
                json.dumps(result)  # the whole report is a plain, persistable receipt


@unittest.skipUnless(HAS_AXIOM, "AXIOM checkout required (cross-repo CI)")
class LessonExchangeWithAxiom(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        os.environ["AXIOM_DATA_DIR"] = str(root / "axiom")
        from superforge.app import create_app
        from superforge.modules import learning
        from bean.integration.axiom_experience import LessonExchange
        from bean.learning.experience_cycle import ExperienceCycle
        from bean.runtime.ecosystem_tools import ToolRegistry
        from bean.runtime.estimation_tools import register_estimation_tools
        create_app({"TESTING": True})
        init_store(str(root / "bean.sqlite"))
        registry = ToolRegistry()
        register_estimation_tools(registry)
        self.learning = learning
        self.cycle = ExperienceCycle(space=lab.SPACE, actions=lab.ACTIONS, policy_path=str(root / "p.sqlite"),
                                     bank_path=str(root / "e.sqlite"), registry=registry, safe_action="fine")
        self.cycle.snapshot("before_lesson")
        for task in lab.spatial_tasks(7, 160):
            self.cycle.run(task, learn=True)
        self.exchange = LessonExchange(self.cycle)

    def tearDown(self):
        self.cycle.close()
        get_store().close()
        os.environ.pop("AXIOM_DATA_DIR", None)
        self.temp.cleanup()

    def _transfer(self, family, tasks):
        return self.cycle.transfer(family, probes=tasks[:12], holdouts=tasks[12:], frozen_snapshot="before_lesson")

    def test_only_audited_lessons_are_proposed_and_a_human_rollback_stops_them(self):
        self._transfer("math", lab.math_tasks(7, 52))
        self._transfer("periodic", lab.periodic_tasks(7, 52))
        self.assertIsNone(self.exchange.export("periodic"), "a refused lesson is never proposed")
        proposal = self.exchange.export("math")
        self.assertEqual(self.exchange.export("math"), proposal, "proposing twice does not duplicate")
        from superforge.db import db
        with db() as con:
            row = dict(con.execute("SELECT * FROM learning_proposals WHERE proposal_id=?", (proposal,)).fetchone())
        self.assertEqual((row["status"], row["execution_permission"]), ("proposed", "proposal_only"))
        change = json.loads(row["proposed_change"])
        self.assertEqual(change["audit_sha256"], self.cycle.transfer_decision("math")["audit_sha256"])

        task = lab.math_tasks(99, 1, prefix="live")[0]
        self.learning.review(proposal, decision="approve_human", reviewer="planner", notes="matches our checks")
        self.assertEqual(self.exchange.sync()["lessons_refused"], [])
        self.assertEqual(self.cycle.run(task, learn=False)["why"], "policy experienced (frozen)")

        self.learning.review(proposal, decision="rollback", reviewer="planner", notes="customer requires fine runs")
        synced = self.exchange.sync()
        self.assertEqual(synced["lessons_refused"], ["math"])
        self.assertEqual(self.exchange.sync()["lessons_refused"], [], "a rollback is applied once")
        receipt = self.cycle.run(task, learn=False)
        self.assertEqual(receipt["action"], "fine")
        self.assertIn("rolled back in AXIOM by planner", receipt["why"])
        self.assertIn("transfer:math", [c["claim_b_key"] for c in self.cycle.open_contradictions()])

    def test_approved_axiom_findings_reach_bean_and_rollbacks_retract_them(self):
        finding = self.learning.propose(
            title="Synthetic finding", problem_statement="Synthetic shop data", proposed_change='{"kind":"note"}',
            target_module="capacity", evidence=[], validation_plan="n/a", rollback_plan="n/a")
        pending = self.learning.propose(
            title="Unreviewed", problem_statement="Synthetic", proposed_change='{"kind":"note"}',
            target_module="capacity", evidence=[], validation_plan="n/a", rollback_plan="n/a")
        self.assertEqual(self.exchange.sync()["imported"], [], "nothing crosses before a person approves it")
        self.learning.review(finding, decision="approve_human", reviewer="lead", notes="ok")
        self.assertEqual(self.exchange.sync()["imported"], [finding])
        self.assertEqual(self.exchange.sync()["imported"], [])
        available = self.exchange.available_findings()
        self.assertEqual([(f["source_ref"], f["approved_by"]) for f in available], [(finding, "lead")])
        self.assertNotIn(pending, [f["source_ref"] for f in available])
        self.learning.review(finding, decision="rollback", reviewer="lead", notes="superseded")
        self.assertEqual(self.exchange.sync()["retracted"], [finding])
        self.assertEqual(self.exchange.available_findings(), [])


if __name__ == "__main__":
    unittest.main()
