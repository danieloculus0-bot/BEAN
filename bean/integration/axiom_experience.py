"""AXIOM <-> BEAN experiential-learning adapter (QCDSM).

Runs in the same environment as an AXIOM installation and calls its modules
in-process (``superforge.modules.qcdsm_learning`` and ``learning``). Every
consequential output is an AXIOM ``learning_proposal`` that a person approves,
rejects, defers or rolls back; BEAN changes no forecast, rate, schedule or
policy on its own and never addresses an individual.

Loop: AXIOM evidence -> deterministic evaluation -> retained experience
(hypotheses, outcomes, contradictions) -> proposals (forecast adjustment,
recommendation, rollback) -> human disposition in AXIOM -> next decision recalls it.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from bean.learning.experiential_judgment import ExperienceLedger
from bean.learning.intervention_evaluation import evaluate

CAPACITY_METRIC = ("absent_headcount", "scheduled_headcount")
ADJUSTMENT_VALIDITY_DAYS = 182


class AxiomExperienceLoop:
    def __init__(self, ledger: ExperienceLedger | None = None, *, actor: str = "bean"):
        from superforge.modules import learning, qcdsm_learning  # AXIOM checkout required
        self.ledger = ledger or ExperienceLedger()
        self.learning = learning
        self.axiom = qcdsm_learning
        self.actor = actor

    def evaluate_trial(self, trial_key: str, *, min_periods: int = 4) -> dict:
        evidence = self.axiom.intervention_evidence(trial_key)
        evaluation = evaluate(evidence, min_periods=min_periods)
        digest = self.axiom.record_intervention_evaluation(trial_key, evaluation, actor=self.actor)
        memory = self.ledger.record_evaluation(evaluation)
        proposals, challenges = [], []
        for m, mem in zip(evaluation["metrics"], memory):
            spec = next(x for x in evidence["metrics"] if x["name"] == m["name"])
            if m["verdict"] == "supported" and (spec["numerator"], spec["denominator"]) == CAPACITY_METRIC and not mem["duplicate"]:
                proposals.append(self._propose_adjustment(evidence, evaluation, m, digest))
            if mem.get("conflict_id"):
                result = self._challenge_dependents(evaluation, m, mem)
                challenges.extend(result["challenges"])
                proposals.extend(result["rollbacks"])
        return {"evaluation": evaluation, "axiom_evaluation_sha256": digest, "memory": memory,
                "proposals": proposals, "challenges": challenges}

    def _propose_adjustment(self, evidence: dict, evaluation: dict, metric: dict, digest: str) -> str:
        start = evidence["windows"]["followup"][1]
        change = {"kind": "rate_delta", "department": evaluation["department"],
                  "metric": "/".join(CAPACITY_METRIC), "rate_delta": metric["effect"], "interval": metric["interval_95"],
                  "valid_from": start,
                  "valid_until": (date.fromisoformat(start) + timedelta(days=ADJUSTMENT_VALIDITY_DAYS)).isoformat(),
                  "trial_key": evaluation["trial_key"], "intervention_label": evaluation["intervention_label"],
                  "evaluation_sha256": digest}
        econ = evaluation["economics"]
        return self.learning.propose(
            title=f"Effective-capacity adjustment for {evaluation['department']} after '{evaluation['intervention_label']}'",
            problem_statement=(f"Trial {evaluation['trial_key']} reduced the absence rate by {-metric['effect']:.3%} relative "
                               f"to comparison departments (95% interval {metric['interval_95']}). Forecasts still assume "
                               f"the pre-intervention rate."),
            proposed_change=json.dumps(change, sort_keys=True), target_module="capacity",
            evidence=[{"trial_key": evaluation["trial_key"], "evaluation_sha256": digest,
                       "roi": econ.get("roi"), "roi_interval": econ.get("roi_interval")}],
            validation_plan="Compare forecast against measured absence for the next 8 periods; expires after 182 days.",
            rollback_plan="Roll back this proposal; capacity forecasts revert to the measured baseline.",
            risk_level="medium", actor=self.actor)

    def _approved_capacity_proposals(self) -> list[dict]:
        from superforge.db import db
        with db() as con:
            rows = con.execute("SELECT proposal_id, proposed_change FROM learning_proposals "
                               "WHERE target_module='capacity' AND status='approved_for_human_execution'").fetchall()
        out = []
        for r in rows:
            try:
                change = json.loads(r["proposed_change"])
            except ValueError:
                continue
            if change.get("kind") == "rate_delta":
                out.append({"proposal_id": r["proposal_id"], **change})
        return out

    def _challenge_dependents(self, evaluation: dict, metric: dict, memory: dict) -> dict:
        recalled = self.ledger.recall(evaluation["intervention_label"], metric["name"], evaluation.get("context") or {})
        prior = {x["trial_key"] for x in recalled["supporting"] if x["matching_context"]}
        challenges, rollbacks = [], []
        for adj in self._approved_capacity_proposals():
            if adj.get("trial_key") not in prior:
                continue
            review = self.ledger.challenge_adjustment(
                adjustment_ref=f"axiom:learning_proposal:{adj['proposal_id']}", revision=adj["evaluation_sha256"],
                conflict_id=memory["conflict_id"],
                summary=f"Keep applying {adj['proposal_id']} to {adj['department']} capacity forecasts")
            challenges.append({"proposal_id": adj["proposal_id"], **review})
            rollbacks.append(self.learning.propose(
                title=f"Roll back capacity adjustment {adj['proposal_id']}",
                problem_statement=(f"{evaluation['trial_key']} found {metric['verdict']} for "
                                   f"'{evaluation['intervention_label']}' in a matching context, contradicting "
                                   f"{adj['trial_key']}. Conflict {memory['conflict_id']} awaits review."),
                proposed_change=json.dumps({"kind": "rollback_request", "proposal_id": adj["proposal_id"],
                                            "conflict_id": memory["conflict_id"]}, sort_keys=True),
                target_module="capacity_review",
                evidence=[{"trial_key": evaluation["trial_key"], "conflict_id": memory["conflict_id"],
                           "challenge_id": review.get("challenge_id")}],
                validation_plan="A planner reviews both trials and the conflict before deciding.",
                rollback_plan="If the conflict is resolved in favor of the earlier result, re-approve the adjustment.",
                risk_level="medium", actor=self.actor))
        return {"challenges": challenges, "rollbacks": rollbacks}

    def recommend(self, *, department: str, metric: dict, context: dict, up_to_link_id: int | None = None,
                  propose: bool = True) -> dict:
        """Recall-first recommendation for a department; optionally filed in AXIOM for a person to decide."""
        decision = self.ledger.recommend(metric=metric["name"], context=context, up_to_link_id=up_to_link_id)
        decision["department"] = department
        if propose and decision["choice"]:
            chosen = next(o for o in decision["options"] if o["label"] == decision["choice"])
            ev = chosen["evidence"]
            decision["proposal_id"] = self.learning.propose(
                title=f"{decision['choice_decision'].replace('_', ' ').title()}: '{decision['choice']}' in {department}",
                problem_statement=f"{metric['name']} needs improvement in {department} ({context}).",
                proposed_change=(f"{'Run a measured pilot of' if decision['choice_decision'] != 'recommend' else 'Hold'} "
                                 f"'{decision['choice']}' as a voluntary activity; measure {metric['name']} against "
                                 f"comparison departments. {chosen['reason']}."),
                target_module="leadership",
                evidence=[{"successes": [x["trial_key"] for x in ev["supporting"]],
                           "failures": [x["trial_key"] for x in ev["contradicting"]],
                           "inconclusive": [x["trial_key"] for x in ev["inconclusive"]],
                           "expected_effect": chosen["expected_effect"],
                           "basis": chosen["basis"], "set_aside": chosen["set_aside"], "reason": chosen["reason"],
                           "not_chosen": [{"label": o["label"], "decision": o["decision"], "reason": o["reason"]}
                                          for o in decision["options"] if o["label"] != decision["choice"]]}],
                validation_plan="Baseline and follow-up of at least 4 periods each, with comparison departments.",
                rollback_plan="Stop the activity; no forecast changes until evaluated.", risk_level="low", actor=self.actor)
        return decision
