"""Host-labelled outcomes falsify and revise retained native symbolic rules.

Synthetic fixtures only. They show that recorded experience changes later
local decisions; labels are host attestations, not authenticated truth.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from bean.learning.reasoning_service import NativeReasoningService

DOMAIN = "routing"
# Teaches digit_desc uniquely.
TEACH = [
    {"question": "ORCHID-7 tags A3 B9 C5", "answer": "BCA"},
    {"question": "ORCHID-7 tags X7 Q1 D5", "answer": "XDQ"},
    {"question": "ORCHID-7 tags K2 L8 M4", "answer": "LMK"},
]
GAUGE_MAX = [
    {"question": "HARBOR-4 A=12 B=7 C=19", "answer": "C"},
    {"question": "HARBOR-4 D=10 E=20 F=15", "answer": "E"},
    {"question": "HARBOR-4 G=15 H=22 J=4", "answer": "H"},
]


class ExperienceFalsifiedRuleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "bean.sqlite3"
        self.core = NativeReasoningService(self.db, refute_after=1)  # strict single-label mode (Dec 4 semantics)
        learned = self.core.learn_local(domain=DOMAIN, task_ref="dev", examples=TEACH,
                                        evidence_refs=["fixture:teach"])
        self.assertEqual(learned["operation"], "digit_desc")
        self.original_rule = learned["rule_id"]

    def tearDown(self):
        self.core.close()

    def ask(self, question, domain=DOMAIN):
        return self.core.reason_local(domain=domain, task_ref="t", query=question)

    def report(self, result, expected, ref="fixture:oracle"):
        return self.core.feedback(receipt_id=result["receipt_id"], expected=expected,
                                  evidence_refs=[ref],
                                  adjustment_hypothesis="environment changed")

    def rules(self):
        return [e["data"] for e in self.core.bank.journal.events() if e["kind"] == "local_rule"]

    def test_without_feedback_rule_and_answers_are_unchanged(self):
        self.assertNotIn("experience_refs", self.rules()[0])
        out = self.ask("ORCHID-7 tags A1 B7 C4")
        self.assertEqual(out["answer"], "BCA")
        self.assertEqual(out["refuted_rule_ids"], [])

    def test_confirming_feedback_keeps_rule_active(self):
        out = self.ask("ORCHID-7 tags A1 B7 C4")
        fb = self.report(out, "BCA")
        self.assertTrue(fb["matched"])
        self.assertEqual(fb["rule_revision"]["status"], "no_revision_needed")
        self.assertEqual(self.ask("ORCHID-7 tags G9 H1 J5")["answer"], "GJH")

    def test_refuted_rule_stops_being_applied_and_survivors_must_agree(self):
        out = self.ask("ORCHID-7 tags A1 B4 C7")            # digit_desc -> CBA
        fb = self.report(out, "ABC")                         # world: ascending
        self.assertFalse(fb["matched"])
        self.assertEqual(fb["rule_revision"]["reason"], "insufficient_labelled_experience")
        self.assertCountEqual(fb["rule_revision"]["surviving_hypotheses"],
                              ["digit_asc", "letter_asc"])
        agree = self.ask("ORCHID-7 tags D1 E5 F9")           # both survivors: DEF
        self.assertEqual(agree["status"], "locally_solved")
        self.assertEqual(agree["answer"], "DEF")
        self.assertEqual(agree["refuted_rule_ids"], [self.original_rule])
        disagree = self.ask("ORCHID-7 tags G9 H1 J5")        # HJG vs GHJ
        self.assertEqual(disagree["status"], "abstain")
        self.assertEqual(disagree["reason"], "retained_rules_refuted_by_host_feedback")
        # The original wrong rule is preserved as history, never deleted.
        self.assertEqual([r["rule_id"] for r in self.rules()], [self.original_rule])

    def test_single_refutation_can_isolate_a_hypothesis_but_needs_three_labels_to_retain(self):
        out = self.ask("ORCHID-7 tags A1 B7 C4")             # BCA, truth ABC
        first = self.report(out, "ABC")["rule_revision"]
        self.assertEqual(first["surviving_hypotheses"], ["letter_asc"])
        self.assertEqual(first["status"], "abstain")         # only one label
        statuses = []
        for q, truth in [("ORCHID-7 tags G9 H1 J5", "GHJ"),
                         ("ORCHID-7 tags Z1 N9 H4", "HNZ")]:
            out = self.ask(q)
            self.assertEqual(out["answer"], truth)            # version space answer
            statuses.append(self.report(out, truth)["rule_revision"]["status"])
        self.assertEqual(statuses, ["abstain", "revised_local_rule"])
        revised = self.rules()[-1]
        self.assertEqual(revised["operation"], "letter_asc")
        self.assertEqual(revised["revises_rule_ids"], [self.original_rule])
        self.assertEqual(revised["origin"], "host_feedback_revision")
        # Restart: the revised rule, not the refuted one, decides.
        self.core.close()
        self.core = NativeReasoningService(self.db, refute_after=1)  # strict single-label mode (Dec 4 semantics)
        unseen = self.ask("ORCHID-7 tags W2 V7 Y4")
        self.assertEqual(unseen["answer"], "VWY")
        self.assertEqual(unseen["rules_used"], [revised["rule_id"]])
        self.assertEqual(unseen["refuted_rule_ids"], [self.original_rule])

    def test_refuted_operation_cannot_be_relearned_with_fresh_examples(self):
        out = self.ask("ORCHID-7 tags A1 B7 C4")
        self.report(out, "ABC")
        again = self.core.learn_local(
            domain=DOMAIN, task_ref="dev-again", evidence_refs=["fixture:teach-3"], examples=[
                {"question": "ORCHID-7 tags E3 F9 G5", "answer": "FGE"},
                {"question": "ORCHID-7 tags H7 J1 K5", "answer": "HKJ"},
                {"question": "ORCHID-7 tags M2 N8 P4", "answer": "NPM"},
            ])
        self.assertEqual(again["status"], "abstain")
        self.assertEqual(again["reason"], "candidate_refuted_by_prior_experience")

    def test_experience_resolves_ambiguous_teaching(self):
        # Ambiguous between digit_asc and letter_asc on their own:
        out = self.ask("ORCHID-7 tags A1 B7 C4")
        self.report(out, "ABC")                              # rules out digit_asc
        taught = self.core.learn_local(
            domain=DOMAIN, task_ref="dev-amb", evidence_refs=["fixture:teach-4"], examples=[
                {"question": "ORCHID-7 tags A1 B4 C7", "answer": "ABC"},
                {"question": "ORCHID-7 tags D1 E5 F9", "answer": "DEF"},
                {"question": "ORCHID-7 tags J1 K2 L3", "answer": "JKL"},
            ])
        self.assertEqual(taught["status"], "learned_local_rule")
        self.assertEqual(taught["operation"], "letter_asc")
        self.assertTrue(self.rules()[-1]["experience_refs"])

    def test_contradictory_labels_lead_to_abstention_not_a_guess(self):
        out = self.ask("ORCHID-7 tags A1 B7 C4")
        self.report(out, "ABC")
        again = self.ask("ORCHID-7 tags A1 B7 C4")
        self.assertEqual(again["answer"], "ABC")
        self.report(again, "CBA", ref="fixture:conflicting")
        after = self.ask("ORCHID-7 tags D1 E5 F9")
        self.assertEqual(after["status"], "abstain")
        self.assertEqual(after["surviving_hypotheses"], [])
        self.assertEqual(len(self.rules()), 1)

    def test_gauge_drift_is_revised_and_used(self):
        self.core.learn_local(domain="gauge", task_ref="dev", evidence_refs=["fixture:g"],
                              examples=GAUGE_MAX)
        statuses = []
        for q, truth in [("HARBOR-4 K=3 L=9 M=6", "K"),
                         ("HARBOR-4 N=8 P=2 Q=5", "P"),
                         ("HARBOR-4 R=1 S=7 T=4", "R")]:
            out = self.ask(q, domain="gauge")
            self.assertEqual(out["status"], "locally_solved")
            statuses.append(self.report(out, truth)["rule_revision"]["status"])
        self.assertEqual(statuses, ["abstain", "abstain", "revised_local_rule"])
        self.assertEqual(self.ask("HARBOR-4 U=40 V=11 W=25", domain="gauge")["answer"], "V")


if __name__ == "__main__":
    unittest.main()


class SustainedContradictionTests(unittest.TestCase):
    """Default refute_after=2: one stray label cannot silence a supported rule (Dec 16)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.core = NativeReasoningService(Path(self.temp.name) / "bean.sqlite3")
        self.core.learn_local(domain=DOMAIN, task_ref="dev", examples=TEACH, evidence_refs=["fixture:teach"])

    def tearDown(self):
        self.core.close()

    def ask(self, q, domain=DOMAIN):
        return self.core.reason_local(domain=domain, task_ref="t", query=q)

    def report(self, out, expected):
        return self.core.feedback(receipt_id=out["receipt_id"], expected=expected, evidence_refs=["fixture:x"],
                                  adjustment_hypothesis="label")

    def test_one_false_label_does_not_silence_the_rule(self):
        for q, truth in [("ORCHID-7 tags A1 B7 C4", "BCA"), ("ORCHID-7 tags G9 H1 J5", "GJH")]:
            self.report(self.ask(q), truth)
        self.report(self.ask("ORCHID-7 tags D1 E5 F9"), "DEF")        # a single wrong label
        after = self.ask("ORCHID-7 tags K2 L8 M5")
        self.assertEqual(after["status"], "locally_solved")
        self.assertEqual(after["answer"], "LMK")
        self.assertEqual(after["refuted_rule_ids"], [])

    def test_sustained_contradiction_refutes_and_revises(self):
        self.core.learn_local(domain="gauge", task_ref="dev", evidence_refs=["fixture:g"], examples=GAUGE_MAX)
        statuses = []
        for q, truth in [("HARBOR-4 K=3 L=9 M=6", "K"), ("HARBOR-4 N=8 P=2 Q=5", "P"),
                         ("HARBOR-4 R=1 S=7 T=4", "R"), ("HARBOR-4 A=5 B=1 C=9", "B")]:
            out = self.ask(q, domain="gauge")
            if out["status"] != "locally_solved":
                statuses.append("abstained")
                continue
            statuses.append(self.report(out, truth)["rule_revision"]["status"])
        self.assertIn("revised_local_rule", statuses)
        self.assertEqual(self.ask("HARBOR-4 U=40 V=11 W=25", domain="gauge")["answer"], "V")
