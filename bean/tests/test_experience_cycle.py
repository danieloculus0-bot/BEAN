"""The universal experience cycle, measured end to end with BEAN's own estimation tools.

No external checkout needed: the source (curve length) and targets (integrals and
the aliasing negative control) use tools inside BEAN. Every outcome is checked
against an independent closed-form reference, never against the estimator itself.
"""
import tempfile
import unittest
from pathlib import Path

from bean.evaluation import universal_transfer_lab as lab
from bean.learning.experience_cycle import ExperienceCycle
from bean.memory.store import get_store, init_store
from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools
from bean.runtime.estimation_tools import register_estimation_tools


def _registry():
    registry = ToolRegistry()
    register_estimation_tools(registry)
    return registry


class ExperienceCycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        init_store(str(self.root / "bean.sqlite"))
        self.registry = _registry()
        self.cycle = self._open()

    def tearDown(self):
        self.cycle.close()
        get_store().close()
        self.temp.cleanup()

    def _open(self):
        return ExperienceCycle(space=lab.SPACE, actions=lab.ACTIONS, policy_path=str(self.root / "policy.sqlite"),
                               bank_path=str(self.root / "experience.sqlite"), registry=self.registry, safe_action="fine")

    def _train(self, n=160, seed=7):
        self.cycle.snapshot("before_lesson")
        return [self.cycle.run(t, learn=True) for t in lab.spatial_tasks(seed, n)]

    def _mean(self, tasks, policy, honor=False):
        rows = [self.cycle.run(t, learn=False, record=False, policy=policy, honor_transfer=honor) for t in tasks]
        return sum(r["reward"] for r in rows) / len(rows)

    def test_learns_from_verified_outcomes_and_keeps_every_episode(self):
        receipts = self._train()
        self.assertTrue(all(r["outcome"]["verified_by"] == "closed-form arc length" for r in receipts))
        # Every tool was tried before the policy was trusted (the greedy learner alone never explores).
        self.assertTrue(any(r["why"].startswith("exploring coarse") for r in receipts))
        self.assertTrue(any(not r["outcome"]["correct"] for r in receipts), "failures are retained too")
        self.assertEqual(len(self.cycle.bank.events_of("episode")), len(receipts))
        agree, disagree = self.cycle.recall([-4], "spatial"), self.cycle.recall([4], "spatial")
        self.assertGreater(agree["q_values"]["coarse"], agree["q_values"]["fine"])
        self.assertLess(disagree["q_values"]["coarse"], disagree["q_values"]["fine"])
        early = sum(r["reward"] for r in receipts[:40]) / 40
        late = sum(r["reward"] for r in receipts[-40:]) / 40
        self.assertGreater(late, early)

    def test_learned_policy_beats_controls_on_unseen_source_tasks(self):
        self._train()
        unseen = lab.spatial_tasks(1007, 40, prefix="hold")
        learned = self._mean(unseen, "experienced")
        self.assertGreater(learned, self._mean(unseen, "strong"))
        self.assertGreater(learned, self._mean(unseen, "no_memory"))

    def test_transfers_where_it_holds_and_refuses_the_aliasing_control(self):
        self._train()
        math = lab.math_tasks(7, 52)
        accepted = self.cycle.transfer("math", probes=math[:12], holdouts=math[12:], frozen_snapshot="before_lesson")
        self.assertEqual(accepted["decision"], "accepted", accepted["reason"])
        self.assertTrue(accepted["audit"]["passed"])
        self.assertTrue(set(accepted["audit"]["controls"]) == {"frozen", "no_memory", "grammar_matched", "strong"})

        periodic = lab.periodic_tasks(7, 52)
        refused = self.cycle.transfer("periodic", probes=periodic[:12], holdouts=periodic[12:],
                                      frozen_snapshot="before_lesson")
        self.assertEqual(refused["decision"], "rejected")
        self.assertIsNotNone(refused["conflict_id"])
        self.assertEqual([c["claim_b_key"] for c in self.cycle.open_contradictions()], ["transfer:periodic"])

        # The refusal changes later behavior: unseen aliasing tasks now get the safe tool and come out right.
        unseen = lab.periodic_tasks(99, 20, prefix="new")
        self.assertEqual(self._mean(unseen, "experienced", honor=True), 3.0)
        self.assertEqual(self._mean(unseen, "experienced", honor=False), -21.0)
        receipt = self.cycle.run(unseen[0], learn=False)
        self.assertEqual(receipt["action"], "fine")
        self.assertIn("lesson refused for periodic", receipt["why"])
        # Unseen math tasks still get the lesson.
        self.assertGreater(self._mean(lab.math_tasks(99, 30, prefix="new"), "experienced", honor=True), 3.0)

    def test_contradictory_evidence_revises_an_accepted_lesson(self):
        self._train()
        math = lab.math_tasks(7, 52)
        self.assertEqual(self.cycle.transfer("math", probes=math[:12], holdouts=math[12:],
                                             frozen_snapshot="before_lesson")["decision"], "accepted")
        # New "math" work arrives that the lesson does not fit (aliasing integrands filed under math).
        contrary = [lab.Integral(f"late-{i}", t.integrand, t.tol, family="math")
                    for i, t in enumerate(lab.periodic_tasks(31, 52))]
        revised = self.cycle.transfer("math", probes=contrary[:12], holdouts=contrary[12:],
                                      frozen_snapshot="before_lesson")
        self.assertEqual(revised["decision"], "rejected")
        self.assertEqual(self.cycle.transfer_decision("math")["decision"], "rejected", "the newest evidence wins")
        self.assertEqual(self.cycle.run(math[0], learn=False)["action"], "fine")
        history = [t["decision"] for t in self.cycle.bank.events_of("transfer") if t["target_family"] == "math"]
        self.assertEqual(history, ["accepted", "rejected"], "the superseded decision stays on record")

    def test_restart_restores_the_scored_policy_and_its_decisions(self):
        self._train()
        with self.assertRaises(ValueError):
            self.cycle.checkpoint(lab.spatial_tasks(5, 29))
        filed = self.cycle.checkpoint(lab.spatial_tasks(2007, 40, prefix="val"))
        self.assertTrue(filed["promotable"])
        periodic = lab.periodic_tasks(7, 52)
        self.cycle.transfer("periodic", probes=periodic[:12], holdouts=periodic[12:], frozen_snapshot="before_lesson")
        q = {k: list(v) for k, v in self.cycle.runtime.policy.q.items()}
        unseen = lab.spatial_tasks(3007, 30, prefix="after")
        before = [self.cycle.run(t, learn=False, record=False)["action"] for t in unseen]
        self.cycle.close()

        self.cycle = self._open()
        self.assertEqual(self.cycle.runtime.policy.q, q)
        self.assertEqual([self.cycle.run(t, learn=False, record=False)["action"] for t in unseen], before)
        self.assertEqual(self.cycle.transfer_decision("periodic")["decision"], "rejected")
        self.assertEqual(self.cycle.run(periodic[0], learn=False)["action"], "fine")

    def test_unscored_learning_is_not_restored(self):
        self._train(n=40)
        self.cycle.close()
        self.cycle = self._open()
        self.assertEqual(self.cycle.runtime.policy.q, {}, "only scored checkpoints survive a restart")

    def test_toolbox_reports_each_portfolio_program_honestly(self):
        rows = register_ecosystem_tools(ToolRegistry())
        programs = {r["program"] for r in rows}
        self.assertTrue({"ez-cad", "ez-cam", "ez-fea", "ezstimate", "ez-fair", "ez-ppap", "ez-office",
                         "axiom", "ez-methods"} <= programs)
        for row in rows:
            self.assertTrue(row["status"].startswith("integrated") or row["reason"], row)


class CoverageMatrixTests(unittest.TestCase):
    def test_every_row_points_at_real_code_and_integrated_rows_are_wired(self):
        from bean.learning.coverage import ADAPTER, INTEGRATED, matrix
        root = Path(__file__).resolve().parents[2]
        for row in matrix():
            self.assertTrue((root / row["path"]).exists(), row["path"])
            if row["status"] in (INTEGRATED, ADAPTER):
                module = Path(row["path"]).with_suffix("").as_posix().replace("/", ".")
                wired = (root / row["wired_through"]).read_text()
                self.assertTrue(module in wired or row["path"] == row["wired_through"], row["component"])
            else:
                self.assertTrue(row["note"], row["component"])


if __name__ == "__main__":
    unittest.main()
