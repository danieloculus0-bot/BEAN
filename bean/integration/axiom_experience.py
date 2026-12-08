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

import hashlib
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
                  "valid_from": start, "effect_start": evidence["windows"]["followup"][0],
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

    # --- universal module contract (AXIOM learning_contract) ---------------
    def evaluate_calibration_segment(self, module: str, decision_type: str, segment: dict, *, as_of: str,
                                      min_observations: int = 3, valid_days: int = 182, unit_cost: float | None = None) -> dict:
        """Evaluate one segment's predicted-vs-actual record; propose, reinforce or challenge a calibration."""
        from bean.learning.intervention_evaluation import evaluate_calibration
        from superforge.db import db
        from superforge.modules import learning_contract as lc
        evidence = lc.calibration_evidence(module, decision_type, segment)
        current = lc.calibrations_for(module, decision_type, segment, as_of=as_of)["applied"]
        approved = current[0] if current else None
        since = approved.get("learned_through") if approved else None
        ev = evaluate_calibration(evidence, min_observations=min_observations, since=since)
        memory = self.ledger.record_calibration(ev, approved=approved)
        out = {"evaluation": ev, "memory": memory, "approved": approved, "proposals": [], "challenges": [],
               "action": "none"}
        if memory["duplicate"]:
            out["action"] = "already evaluated"
            return out
        if memory["conflict_id"] and approved:
            review = self.ledger.challenge_adjustment(
                adjustment_ref=f"axiom:learning_proposal:{approved['proposal_id']}", revision=approved.get("learned_through", ""),
                conflict_id=memory["conflict_id"], summary=f"Keep applying calibration {approved['proposal_id']}")
            out["challenges"].append({"proposal_id": approved["proposal_id"], **review})
            out["proposals"].append(self.learning.propose(
                title=f"Roll back calibration {approved['proposal_id']}",
                problem_statement=f"Newer outcomes contradict it: {ev['reason']} (95% interval {ev.get('interval_95')}).",
                proposed_change=json.dumps({"kind": "rollback_request", "proposal_id": approved["proposal_id"],
                                            "conflict_id": memory["conflict_id"],
                                            "plain": {"learned": "Recent jobs no longer show the bias this calibration corrects.",
                                                      "recommend": "Roll it back; quotes return to the standard.",
                                                      "matters": "Keeping it would now push quotes the wrong way.",
                                                      "benefit": "avoids over-quoting"}}, sort_keys=True),
                target_module="calibration_review", evidence=[{"evaluation_sha256": ev["evaluation_sha256"],
                                                               "conflict_id": memory["conflict_id"]}],
                validation_plan="Estimator reviews the newer jobs.", rollback_plan="Re-approve if the newer jobs were unusual.",
                risk_level="medium", actor=self.actor))
            out["action"] = "challenged and proposed rollback"
            return out
        if approved or ev["verdict"] != "supported":
            out["action"] = "approved calibration still holds" if approved else f"no calibration: {ev['reason']}"
            return out
        with db() as con:
            prior = [json.loads(r[0]) for r in con.execute(
                "SELECT proposed_change FROM learning_proposals WHERE target_module='calibration' AND status IN "
                "('rejected','deferred') AND proposed_change LIKE ?", (f'%"evidence_sha256": "{ev["evaluation_sha256"]}"%',))]
        if prior:
            out["action"] = "not re-proposed: a person already declined this exact evidence"
            return out
        change = {"kind": ev["kind"], ("ratio" if ev["kind"] == "ratio" else "delta"): ev["estimate"],
                  "interval": ev["interval_95"], "segment_key": ev["segment_key"], "learned_through": ev["learned_through"],
                  "valid_from": as_of,
                  "valid_until": (date.fromisoformat(as_of) + timedelta(days=valid_days)).isoformat(),
                  "evidence_sha256": ev["evaluation_sha256"], "jobs": ev["jobs"], "plain": _plain_calibration(ev, unit_cost)}
        out["proposals"].append(self.learning.propose(
            title=f"Calibrate {module} {decision_type} for {ev['segment_key'].split(':', 2)[2]}",
            problem_statement=change["plain"]["learned"], proposed_change=json.dumps(change, sort_keys=True),
            target_module="calibration", evidence=[{"predictions": ev["observations"], "jobs": ev["jobs"],
                                                    "evaluation_sha256": ev["evaluation_sha256"]}],
            validation_plan="Next jobs' actuals are compared with the calibrated value; contradictions are challenged.",
            rollback_plan="Roll back the proposal; predictions return to the standard.", risk_level="medium", actor=self.actor))
        out["action"] = "proposed calibration"
        return out


    def investigate_department(self, department: str, *, start: str, end: str, deteriorated: str,
                                job_variance: list[dict] | None = None, propose: bool = True) -> dict:
        """Morale-first cross-domain investigation over AXIOM department metrics."""
        from bean.learning.cross_domain import investigate
        series = {}
        for name, (num, den) in RATIO_SERIES.items():
            rows = self.axiom._ratio_series(department, num, den, start, end)
            if rows:
                series[name] = [{"period_end": r["period_end"], "value": r["numerator"] / r["denominator"]}
                                for r in rows if r["denominator"] > 0]
        report = investigate(department, series, deteriorated=deteriorated, job_variance=job_variance)
        morale = [c for c in report["chains"] if c["morale_rooted"]]
        if propose and morale:
            path = " -> ".join(morale[0]["path"])
            report["proposal_id"] = self.learning.propose(
                title=f"Morale first in {department}: test relief for {morale[0]['path'][0].replace('_', ' ')}",
                problem_statement=f"{deteriorated} worsened; association found along {path}.",
                proposed_change=json.dumps({"kind": "measured_pilot", "department": department, "chain": morale[0]["path"],
                                            "plain": {"learned": f"In {department}, {path.replace('_', ' ')} move together across weeks.",
                                                      "matters": f"Fixing {deteriorated} alone may miss what drives it.",
                                                      "recommend": "Pilot a voluntary workload-relief measure (redistribution or "
                                                                   "recovery days) with comparison departments, and measure all linked metrics.",
                                                      "benefit": "estimated after the pilot from measured changes, not assumed"}},
                                           sort_keys=True),
                target_module="leadership", evidence=[{"investigation_sha256": report["investigation_sha256"],
                                                       "links": morale[0]["links"]}],
                validation_plan="12-week baseline and follow-up against comparison departments.",
                rollback_plan="Stop the pilot.", risk_level="low", actor=self.actor)
        return report


RATIO_SERIES = {"overtime_per_head": ("overtime_hours", "scheduled_headcount"),
                "absence_rate": ("absent_headcount", "scheduled_headcount"),
                "defect_rate": ("defect_count", "pieces_inspected"),
                "late_rate": ("late_operations", "operations_completed"),
                "capacity_shortfall_rate": ("shortfall_hours", "required_hours")}


def _plain_calibration(ev: dict, unit_cost: float | None) -> dict:
    seg = ev["segment"]
    where = ", ".join(f"{k} {v}" for k, v in seg.items())
    if ev["kind"] == "ratio":
        pct = (ev["estimate"] - 1) * 100
        learned = (f"For {ev['module']} {ev['decision_type'].replace('_', ' ')} at {where}, actual results ran "
                   f"{abs(pct):.0f}% {'over' if pct > 0 else 'under'} the standard on {len(ev['observations'])} recent "
                   f"operations across {len(ev['jobs'])} job{'s' if len(ev['jobs']) != 1 else ''} ({', '.join(ev['jobs'])}).")
        recommend = f"Multiply the standard by {ev['estimate']:.2f} for new quotes and plans in this segment."
    else:
        learned = f"For {ev['module']} {ev['decision_type']} at {where}, actuals differed by {ev['estimate']:+.2f} on average."
        recommend = f"Add {ev['estimate']:+.2f} to the standard for new quotes and plans in this segment."
    return {"learned": learned, "recommend": recommend,
            "matters": "Quotes and schedules built on the standard would keep missing in the same direction.",
            "benefit": ("unpriced; see the next quote" if unit_cost is None else f"about ${unit_cost:,.0f} per job less error"),
            "confidence": f"95% range {ev['interval_95'][0]:.2f}–{ev['interval_95'][1]:.2f}"}


# --- BEAN <-> AXIOM lesson exchange ----------------------------------------------
LESSON_MODULE = "bean_lessons"
_ACTIVE = "approved_for_human_execution"


class LessonExchange:
    """Two-way traffic between BEAN's experience cycle and AXIOM's human review queue.

    BEAN -> AXIOM: a lesson that passed BEAN's held-out transfer audit is *proposed*
    (never applied) as an AXIOM learning proposal carrying its audit hashes.
    AXIOM -> BEAN: ``sync`` reads human dispositions. Approved AXIOM findings become
    available to BEAN as exchange receipts; a rollback retracts them. A person rolling
    back a BEAN lesson makes BEAN stop applying that lesson to that task family and
    files the rollback with the Contradiction Court.
    Every step is a receipt in BEAN's hash-chained experience journal.
    """

    def __init__(self, cycle, *, actor: str = "bean"):
        from superforge.modules import learning  # AXIOM checkout required
        self.cycle, self.learning, self.actor = cycle, learning, actor

    def _exchanges(self) -> dict:
        latest = {}
        for row in self.cycle.bank.events_of("exchange"):
            latest[(row["direction"], row["source_ref"])] = row
        return latest

    def export(self, family: str) -> str | None:
        """Propose the lesson for ``family`` to AXIOM if, and only if, BEAN's own audit accepted it."""
        decision = self.cycle.transfer_decision(family)
        if not decision or decision["decision"] != "accepted":
            return None
        for row in self._exchanges().values():
            if row["direction"] == "bean_to_axiom" and row.get("selection_sha256") == decision["selection_sha256"]:
                return row["source_ref"]  # already proposed
        change = {"kind": "bean_lesson", "space": self.cycle.space, "family": family,
                  "effect": "advisory: which estimate resolution can be trusted for this task family",
                  "selection_sha256": decision["selection_sha256"], "audit_sha256": decision["audit_sha256"],
                  "holdout_means": decision["holdout_means"]}
        best_control = max(v for k, v in decision["holdout_means"].items() if k != "experienced")
        proposal_id = self.learning.propose(
            title=f"BEAN lesson '{self.cycle.space}' for {family} tasks",
            problem_statement=(f"BEAN learned '{self.cycle.space}' elsewhere and it beat every control on held-out "
                               f"{family} tasks (mean reward {decision['holdout_means']['experienced']:.2f} vs best control "
                               f"{best_control:.2f})."),
            proposed_change=json.dumps(change, sort_keys=True), target_module=LESSON_MODULE,
            evidence=[{"selection_sha256": decision["selection_sha256"], "audit_sha256": decision["audit_sha256"]}],
            validation_plan="BEAN keeps checking every use against an independent reference; a failed re-audit retracts it.",
            rollback_plan="Roll back this proposal; BEAN stops applying the lesson to this family and uses the safe default.",
            risk_level="low", actor=self.actor)
        self.cycle.bank.record_exchange({"schema": "bean.experience_cycle.exchange.v1", "direction": "bean_to_axiom",
                                         "source_ref": proposal_id, "status": "proposed", "space": self.cycle.space,
                                         "family": family, "selection_sha256": decision["selection_sha256"]})
        return proposal_id

    def sync(self) -> dict:
        """Fold human decisions made in AXIOM back into BEAN."""
        from superforge.db import db
        with db() as con:
            rows = [dict(r) for r in con.execute(
                "SELECT proposal_id, target_module, status, proposed_change, reviewed_by, review_notes "
                "FROM learning_proposals WHERE status IN (?, 'rolled_back', 'rejected')", (_ACTIVE,))]
        seen = self._exchanges()
        imported, retracted, refused = [], [], []
        for r in rows:
            pid = r["proposal_id"]
            ours = seen.get(("bean_to_axiom", pid))
            if ours:  # a BEAN lesson a person has now decided on
                if r["status"] in ("rolled_back", "rejected") and ours["status"] != "retracted":
                    reason = f"{r['status'].replace('_', ' ')} in AXIOM by {r['reviewed_by']}: {r['review_notes']}"
                    self.cycle.bank.record_transfer({
                        "schema": "bean.experience_cycle.transfer.v1", "space": self.cycle.space,
                        "target_family": ours["family"], "decision": "rejected", "reason": reason,
                        "selection_sha256": ours["selection_sha256"], "audit_sha256": None, "holdout_means": None,
                        "probe_advantage": None,
                        "conflict_id": self.cycle._contradiction(ours["family"], reason)})
                    self.cycle.bank.record_exchange({**ours, "status": "retracted", "axiom_status": r["status"]})
                    refused.append(ours["family"])
                elif r["status"] == _ACTIVE and ours["status"] == "proposed":
                    self.cycle.bank.record_exchange({**ours, "status": "available", "axiom_status": r["status"]})
                continue
            if r["target_module"] == LESSON_MODULE:
                continue
            prior = seen.get(("axiom_to_bean", pid))
            if r["status"] == _ACTIVE and not prior:
                self.cycle.bank.record_exchange({
                    "schema": "bean.experience_cycle.exchange.v1", "direction": "axiom_to_bean", "source_ref": pid,
                    "status": "available", "target_module": r["target_module"], "approved_by": r["reviewed_by"],
                    "finding_sha256": hashlib.sha256(r["proposed_change"].encode()).hexdigest()})
                imported.append(pid)
            elif r["status"] == "rolled_back" and prior and prior["status"] == "available":
                self.cycle.bank.record_exchange({**prior, "status": "retracted", "retracted_by": r["reviewed_by"]})
                retracted.append(pid)
        return {"imported": imported, "retracted": retracted, "lessons_refused": refused}

    def available_findings(self) -> list[dict]:
        """AXIOM findings a person approved and nobody has rolled back."""
        return [r for (d, _), r in self._exchanges().items() if d == "axiom_to_bean" and r["status"] == "available"]
