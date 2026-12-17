"""BEAN-only tests (no ecosystem checkouts): maintenance evidence, single-counted losses, RFI guards,
and abstention when a required tool is unreachable. All data is synthetic."""
import json
import tempfile
import unittest
from pathlib import Path

from bean.integration.engineering_rfi import _invented, approve_letterhead, draft_rfi, render_text
from bean.integration.maintenance_constraints import LossLedger, machine_eligibility, route_operations


def task(tid, evidence, status="current", due=None):
    return {"task_id": tid, "task_name": "PM", "frequency_days": 30, "evidence": evidence, "completed_at": None,
            "operator": None, "verified_next_due": due, "verified_status": status}


STATUS = {"as_of": "2026-12-08", "source_sha256": {"workbook": "w", "database": "d"}, "machines": [
    {"machine_id": "A", "machine_name": "a", "department": "", "criticality": "", "open_requests": [],
     "tasks": [task("1", "verified_completion")]},
    {"machine_id": "B", "machine_name": "b", "department": "", "criticality": "", "open_requests": [],
     "tasks": [task("2", "baseline_seed", "unverified")]},
    {"machine_id": "C", "machine_name": "c", "department": "", "criticality": "", "open_requests": [],
     "tasks": [task("3", "verified_completion", "overdue", "2026-11-01")]},
    {"machine_id": "D", "machine_name": "d", "department": "", "criticality": "",
     "open_requests": [{"request_number": "MR-9", "priority": "High"}], "tasks": [task("4", "verified_completion")]},
    {"machine_id": "E", "machine_name": "e", "department": "", "criticality": "", "open_requests": [],
     "tasks": [task("5", "failed_completion", "unverified")]},
]}


class MaintenanceEvidence(unittest.TestCase):
    def test_baseline_and_failed_records_are_not_verified_maintenance(self):
        e = machine_eligibility(STATUS)["machines"]
        self.assertEqual({k: v["state"] for k, v in e.items()},
                         {"A": "eligible", "B": "unverified", "C": "ineligible", "D": "eligible", "E": "ineligible"})
        self.assertTrue(e["D"]["capacity_at_risk"])
        self.assertIn("baseline seed", e["B"]["reasons"][0])

    def test_routing_prefers_unrisked_eligible_and_never_silently_uses_unverified(self):
        e = machine_eligibility(STATUS)
        routed = route_operations([{"op": 10, "process": "x"}, {"op": 20, "process": "y"}, {"op": 30, "process": "z"}],
                                  {"x": ["D", "A"], "y": ["B"], "z": ["C", "E"]}, e)
        self.assertEqual(routed[0]["machine_id"], "A")                 # D eligible but capacity at risk
        self.assertEqual(routed[1]["routing"], "needs_human_confirmation")
        self.assertEqual(routed[2]["routing"], "no_eligible_machine")


class MaintenanceEdgeCases(unittest.TestCase):
    def test_verified_completion_without_frequency_is_not_current(self):
        status = {"as_of": "2026-12-08", "source_sha256": {}, "machines": [
            {"machine_id": "F", "machine_name": "f", "department": "", "criticality": "", "open_requests": [],
             "tasks": [{**task("6", "verified_completion", "unverified"), "frequency_days": None}]},
            {"machine_id": "G", "machine_name": "g", "department": "", "criticality": "", "open_requests": [],
             "tasks": [task("7", "unconfirmed_result", "unverified")]}]}
        e = machine_eligibility(status)["machines"]
        self.assertEqual(e["F"]["state"], "unverified")
        self.assertIn("currency cannot be established", e["F"]["reasons"][0])
        self.assertEqual(e["G"]["state"], "unverified")


class SingleCountedLoss(unittest.TestCase):
    def test_one_event_cited_by_many_modules_counts_once(self):
        ledger = LossLedger()
        self.assertTrue(ledger.record(event_id="DT-1", amount=400, category="downtime", module="maintenance")["counted"])
        self.assertFalse(ledger.record(event_id="DT-1", amount=400, category="downtime", module="delivery")["counted"])
        self.assertFalse(ledger.record(event_id="DT-1", amount=400, category="downtime", module="finance")["counted"])
        ledger.record(event_id="NCR-1", amount=50, category="scrap", module="quality")
        self.assertEqual(ledger.total(), 450.0)
        self.assertEqual(ledger.by_category(), {"downtime": 400.0, "scrap": 50.0})

    def test_conflicting_amounts_are_kept_not_averaged(self):
        ledger = LossLedger()
        ledger.record(event_id="DT-2", amount=100, category="downtime", module="maintenance")
        row = ledger.record(event_id="DT-2", amount=130, category="downtime", module="finance")
        self.assertEqual(row["amount"], 100.0)
        self.assertEqual(row["conflicting_amounts"], [{"module": "finance", "amount": 130.0}])


REVIEW = {"pdf_sha256": "f" * 64, "title_block": {"part_number": "SYN-1", "revision": "A"},
          "requirements": [{"req_id": "REQ-01", "kind": "thread", "text": "4X TAP THRU", "page": 1, "status":
                            "missing_information", "details": {}, "missing": ["thread size", "thread pitch/series"]}],
          "missing_information": [{"req_id": "REQ-01", "text": "4X TAP THRU",
                                   "missing": ["thread size", "thread pitch/series"]}]}


class Adapter:
    adapter_name = model_name = "scripted"

    def __init__(self, note):
        self.note = note

    def complete(self, prompt, context=None):
        return {"raw_text": json.dumps({"cover_note": self.note}), "adapter_name": "scripted"}


class RfiGuards(unittest.TestCase):
    def test_invention_guard(self):
        packet = json.dumps({"text": "4X TAP THRU", "part": "SYN-1"})
        self.assertTrue(_invented("Holes are likely M6x1.0-6H.", packet))
        self.assertTrue(_invented("Per ASTM-B209 the finish is fine.", packet))
        self.assertEqual(_invented("We need the thread details for the tapped holes.", packet), [])

    def test_guard_ignores_hash_digits_and_catches_series_and_number_words(self):
        packet = json.dumps({"drawing_sha256": "5a2b" * 16, "text": "4X TAP THRU"})
        self.assertIn("5", _invented("Use 5 threads per hole.", packet))
        self.assertIn("UNC", _invented("Probably UNC.", packet))
        self.assertIn("QUARTER", _invented("A quarter-inch tap is typical.", packet))

    def test_support_must_come_from_the_referenced_document_with_matching_count(self):
        from bean.integration.engineering_rfi import _supporting_evidence, delegated_support
        req = {"req_id": "REQ-01", "kind": "thread", "text": "4X TAP THRU PER SYN-STD-12", "page": 1,
               "status": "missing_information", "details": {"count": 4, "reference": "SYN-STD-12"},
               "missing": ["thread size"]}
        reviewed = {"requirements": [req], "missing_information": [{"req_id": "REQ-01", "text": req["text"],
                                                                     "missing": ["thread size"]}]}
        gap = reviewed["missing_information"][0]
        self.assertTrue(delegated_support(reviewed, {"SYN-STD-12": "Tapped holes: 4X 1/4-20 UNC-2B THRU"}))
        self.assertFalse(delegated_support(reviewed, {"Other email": "4X 1/4-20 UNC-2B THRU"}))
        self.assertEqual(_supporting_evidence(gap, {"SYN-STD-12": "6X 10-32 UNF THRU"}, req), [])

    def test_document_discrepancies_become_questions_not_crashes(self):
        reviewed = {**REVIEW, "requirements": [], "missing_information": [
            {"req_id": "PO-REVISION", "text": "PO revision B vs drawing A", "missing": ["which revision governs"]}]}
        rfi = draft_rfi(reviewed, {"po_number": "PO-1"})
        self.assertEqual(rfi["items"][0]["req_id"], "PO-REVISION")
        self.assertIsNone(rfi["items"][0]["proposed_resolution"]["basis"])

    def test_no_value_is_ever_proposed_without_package_evidence(self):
        rfi = draft_rfi(REVIEW, {"po_number": "PO-1"})
        self.assertIsNone(rfi["items"][0]["proposed_resolution"]["basis"])
        self.assertEqual(rfi["letterhead"]["status"], "draft_unbranded")
        self.assertEqual(rfi["status"], "awaiting_human_approval")

    def test_llm_drafts_that_add_values_are_rejected(self):
        rfi = draft_rfi(REVIEW, {"po_number": "PO-1"}, adapter=Adapter("Assume #10-32 UNF unless told otherwise."))
        self.assertFalse(rfi["llm_draft"]["used"])
        self.assertNotIn("#10-32", render_text(rfi))

    def test_letterhead_must_match_its_approval(self):
        lh = approve_letterhead("LH-1", "Example Co. (synthetic)", ("1 Example Rd",), approved_by="DC", approval_ref="A1")
        self.assertTrue(lh.verify())
        from dataclasses import replace
        self.assertFalse(replace(lh, address_lines=("2 Other Rd",)).verify())
        self.assertFalse(replace(lh, approved_by="").verify())


class AbstainWhenToolUnreachable(unittest.TestCase):
    """The cycle falls back only to an action it has not learned to distrust; otherwise it abstains."""

    def test_learned_distrust_turns_into_abstention(self):
        from bean.learning.experience_cycle import ExperienceCycle
        from bean.memory.store import get_store, init_store
        from bean.runtime.ecosystem_tools import ToolRegistry

        class T:
            domain = family = "unit"

            def __init__(self, i, hard):
                self.task_id, self.hard, self.down = f"t{i}", hard, False

            def unavailable(self, registry):
                return {"fine"} if self.down else set()

            def observe(self, registry):
                return {"state": [int(self.hard)], "cost": 0.0}

            def act(self, registry, action):
                return {"answer": action, "cost": 1.0 if action == "fine" else 0.0, "tool": action}

            def verify(self, answer):
                ok = answer == "fine" or not self.hard
                return {"correct": ok, "error": None, "verified_by": "unit"}

        with tempfile.TemporaryDirectory() as d:
            init_store(str(Path(d) / "s.sqlite"))
            try:
                cycle = ExperienceCycle(space="unit", actions=("coarse", "fine"), policy_path=str(Path(d) / "p"),
                                        bank_path=str(Path(d) / "b"), registry=ToolRegistry(), safe_action="fine")
                for i in range(40):
                    cycle.run(T(i, hard=i % 2 == 0), learn=True)
                # learn mode: a known-failing reachable tool is not practiced when the working one is down
                down = T(99, True)
                down.down = True
                self.assertEqual(cycle.run(down, learn=True)["action"], "abstain")
                hard, easy = T(100, True), T(101, False)
                hard.down = easy.down = True
                self.assertEqual(cycle.run(hard, learn=False)["action"], "abstain")
                self.assertEqual(cycle.run(easy, learn=False)["action"], "coarse")
                self.assertEqual(cycle.run(hard, learn=False, policy="no_memory")["action"], "coarse")
                cycle.close()
            finally:
                get_store().close()


if __name__ == "__main__":
    unittest.main()
