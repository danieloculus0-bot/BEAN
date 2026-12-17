"""Experience-based judgment for operational interventions (AXIOM QCDSM loop).

Maturity means accumulated judgment, not accumulated data. This module turns
evaluated intervention outcomes into decisions that change when the evidence
changes, using only BEAN's existing machinery:

- ``speculative_hypotheses`` holds one hypothesis per (intervention, metric);
  ``speculative_evidence_links`` holds every evaluated trial as supporting,
  contradicting or inconclusive evidence. Nothing is deleted; status changes
  are logged in ``speculative_reviews``.
- ``ContradictionCourt`` records an ``outcome_conflict`` when a new result
  contradicts an earlier conclusion in a matching context.
- ``ChallengeGate`` blocks re-applying a forecast adjustment that rests on a
  contradicted conclusion until a person overrides it.

Judgment rules (deterministic, inspectable):
- Recall comes first: every recommendation lists the successes, failures,
  inconclusive trials and open contradictions it was built from.
- Only adequate evidence counts: ``confounded`` and ``insufficient_evidence``
  trials are retained and shown but never pooled as support or failure.
- Context matters: experience transfers only where the applicability keys of
  the new situation (e.g. shift, function) match. Success elsewhere earns a
  measured pilot, not a recommendation.
- Failures are pooled with successes (inverse-variance), so a lesson is not
  built from the trials that happened to work.
- A replayed trial is recognized and does not count twice.
"""
from __future__ import annotations

import hashlib
import json
import math

from bean.cognition.challenge_gate import ChallengeGate, Proposal
from bean.cognition.contradiction_court import ClaimConflict, ConflictType, ContradictionCourt
from bean.memory.store import get_store
from bean.speculation.hypothesis import HypothesisRecord
from bean.speculation.hypothesis_store import (
    get_hypothesis, init_speculation_schema, persist_hypothesis, record_review,
)

SCHEMA = "bean.qcdsm.experience.v1"
SOURCE_TYPE = "axiom_intervention_trial"
ADEQUATE = ("supported", "no_detectable_effect", "adverse")
POLARITY = {"supported": "supports", "no_detectable_effect": "contradicts", "adverse": "contradicts",
            "confounded": "inconclusive", "insufficient_evidence": "inconclusive"}
Z95 = 1.96


def hypothesis_id(label: str, metric: str) -> str:
    key = f"{label.strip().lower()}|{metric.strip().lower()}"
    return "hyp_" + hashlib.sha256(key.encode()).hexdigest()[:12]


def _matches(situation: dict, experience: dict) -> bool:
    shared = set(situation) & set(experience)
    return bool(shared) and all(situation[k] == experience[k] for k in shared)


class ExperienceLedger:
    """BEAN's retained experience of operational interventions, in the Core store."""

    def __init__(self):
        self.conn = init_speculation_schema(get_store()._conn())

    # --- hypotheses ------------------------------------------------------
    def ensure_hypothesis(self, label: str, metric: str, desired_direction: str, *, source: str,
                          mechanism: str = "", session_uuid: str = "axiom-qcdsm") -> str:
        hid = hypothesis_id(label, metric)
        if get_hypothesis(self.conn, hid):
            return hid
        verb = "reduce" if desired_direction == "decrease" else "increase"
        text = f"Intervention '{label.strip()}' may {verb} {metric}" + (f" because {mechanism.strip()}" if mechanism else "")
        persist_hypothesis(self.conn, HypothesisRecord(
            claim_text=text[:1000], claim_type="hypothesis", session_uuid=session_uuid, hypothesis_id=hid,
            evidence_level="hypothetical", confidence=0.3, source=source[:200],
            falsification_path="95% difference-in-differences interval includes zero or reverses in comparable departments",
            resolution_path="measured trials in AXIOM, evaluated by bean.learning.intervention_evaluation",
            action_permission="forbidden_for_action"))
        return hid

    # --- experience ------------------------------------------------------
    def _links(self, hid: str, *, up_to_link_id: int | None = None) -> list[dict]:
        sql = "SELECT id, source_id, polarity, note FROM speculative_evidence_links WHERE hypothesis_id=? AND source_type=?"
        args: list = [hid, SOURCE_TYPE]
        if up_to_link_id is not None:
            sql += " AND id<=?"
            args.append(up_to_link_id)
        return [{"link_id": r["id"], "trial_key": r["source_id"], "polarity": r["polarity"], **json.loads(r["note"])}
                for r in self.conn.execute(sql + " ORDER BY id", args)]

    def latest_link_id(self) -> int:
        row = self.conn.execute("SELECT COALESCE(MAX(id),0) FROM speculative_evidence_links WHERE source_type=?",
                                (SOURCE_TYPE,)).fetchone()
        return int(row[0])

    def record_evaluation(self, evaluation: dict, *, source: str = "axiom") -> list[dict]:
        """Retain an evaluated trial and revise conclusions. Returns one entry per metric."""
        if evaluation.get("schema") != "bean.qcdsm.intervention_evaluation.v1":
            raise ValueError("a bean.qcdsm.intervention_evaluation.v1 result is required")
        results = []
        for m in evaluation["metrics"]:
            hid = self.ensure_hypothesis(evaluation["intervention_label"], m["name"], m["desired_direction"], source=source)
            if any(link["trial_key"] == evaluation["trial_key"] for link in self._links(hid)):
                results.append({"hypothesis_id": hid, "metric": m["name"], "duplicate": True, "conflict_id": None})
                continue
            context = evaluation.get("context") or {}
            before = self.conclusion(evaluation["intervention_label"], m["name"], context)
            econ = evaluation.get("economics") or {}
            note = {"intervention_label": evaluation["intervention_label"], "metric": m["name"],
                    "department": evaluation["department"], "context": context, "verdict": m["verdict"],
                    "desired_direction": m["desired_direction"], "effect": m.get("effect"),
                    "standard_error": m.get("standard_error"), "interval_95": m.get("interval_95"),
                    "naive_change": m.get("treated_change"),
                    "competing_explanations": [e["explanation"] for e in m.get("competing_explanations", [])],
                    "roi": econ.get("roi"), "net_benefit": econ.get("net_benefit"), "cost": econ.get("cost"),
                    "evaluation_sha256": evaluation["evaluation_sha256"]}
            self.conn.execute(
                "INSERT INTO speculative_evidence_links(link_id,hypothesis_id,source_type,source_id,polarity,note) "
                "VALUES(?,?,?,?,?,?)",
                ("lnk_" + hashlib.sha256(f"{hid}|{evaluation['trial_key']}".encode()).hexdigest()[:16], hid,
                 SOURCE_TYPE, evaluation["trial_key"], POLARITY[m["verdict"]], json.dumps(note, sort_keys=True)))
            self.conn.commit()
            after = self.conclusion(evaluation["intervention_label"], m["name"], context)
            conflict_id = None
            if before["decision"] == "recommend" and m["verdict"] in ("no_detectable_effect", "adverse"):
                conflict_id = self._record_conflict(hid, before, evaluation, m)
            self._revise_status(hid, after, conflict_id)
            results.append({"hypothesis_id": hid, "metric": m["name"], "duplicate": False, "verdict": m["verdict"],
                            "decision_before": before["decision"], "decision_after": after["decision"],
                            "conflict_id": conflict_id})
        return results

    def _record_conflict(self, hid: str, before: dict, evaluation: dict, metric: dict) -> str:
        court = ContradictionCourt()
        prior = ",".join(e["trial_key"] for e in before["evidence"]["supporting"])
        conflict = ClaimConflict(
            claim_a_key=f"{hid}:conclusion:{prior}", claim_b_key=f"{hid}:trial:{evaluation['trial_key']}",
            claim_a_id=hid, claim_b_id=evaluation["trial_key"], conflict_type=ConflictType.OUTCOME_CONFLICT,
            severity=0.8, summary=(f"'{evaluation['intervention_label']}' was recommended for {metric['name']} in a "
                                   f"matching context from {prior}, but {evaluation['trial_key']} found "
                                   f"{metric['verdict']} in {evaluation['department']}"))
        court.persist_conflict(conflict)
        court.persist_verdict(court.judge(conflict))
        return conflict.conflict_id

    def _revise_status(self, hid: str, conclusion: dict, conflict_id: str | None) -> None:
        ev = conclusion["evidence"]
        if conflict_id:
            status, level = "weakened", "weakly_supported"
        elif ev["supporting"] and not ev["contradicting"]:
            status, level = "strengthened", "supported"
        elif ev["contradicting"] and not ev["supporting"]:
            status, level = "contradicted", "contradicted"
        elif ev["supporting"] and ev["contradicting"]:
            status, level = "weakened", "weakly_supported"
        else:
            return
        current = get_hypothesis(self.conn, hid)
        if current["status"] != status:
            record_review(self.conn, hid, reviewer="bean.experiential_judgment", review_type="evidence_update",
                          new_status=status, notes=f"decision now {conclusion['decision']}; conflict {conflict_id}")
            self.conn.execute("UPDATE speculative_hypotheses SET evidence_level=? WHERE hypothesis_id=?", (level, hid))
            self.conn.commit()

    # --- recall and judgment ----------------------------------------------
    def labels_for(self, metric: str) -> list[str]:
        rows = self.conn.execute("SELECT note FROM speculative_evidence_links WHERE source_type=?", (SOURCE_TYPE,))
        return sorted({n["intervention_label"] for n in (json.loads(r[0]) for r in rows) if n.get("metric") == metric})

    def recall(self, label: str, metric: str, context: dict, *, up_to_link_id: int | None = None) -> dict:
        hid = hypothesis_id(label, metric)
        links = self._links(hid, up_to_link_id=up_to_link_id)
        for link in links:
            link["matching_context"] = _matches(context, link.get("context") or {})
        conflicts = [dict(r) for r in self.conn.execute(
            "SELECT conflict_id, summary, status FROM claim_conflicts WHERE claim_a_id=? AND status='open'", (hid,))] \
            if self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='claim_conflicts'").fetchone() else []
        return {"hypothesis_id": hid, "label": label, "metric": metric,
                "supporting": [x for x in links if x["polarity"] == "supports"],
                "contradicting": [x for x in links if x["polarity"] == "contradicts"],
                "inconclusive": [x for x in links if x["polarity"] == "inconclusive"],
                "open_conflicts": conflicts}

    def conclusion(self, label: str, metric: str, context: dict, *, up_to_link_id: int | None = None) -> dict:
        evidence = self.recall(label, metric, context, up_to_link_id=up_to_link_id)
        adequate = [x for x in evidence["supporting"] + evidence["contradicting"]
                    if x["matching_context"] and x["verdict"] in ADEQUATE and x.get("standard_error")]
        elsewhere = [x for x in evidence["supporting"] if not x["matching_context"]]
        basis = [{"trial_key": x["trial_key"], "department": x["department"], "verdict": x["verdict"],
                  "effect": x["effect"], "interval_95": x["interval_95"],
                  "applies_because": {k: context[k] for k in set(context) & set(x.get("context") or {})}}
                 for x in adequate]
        set_aside = [{"trial_key": x["trial_key"], "verdict": x["verdict"],
                      "why_not_used": ("different context" if not x["matching_context"]
                                       else "confounded or inconclusive: retained, never counted")}
                     for x in evidence["supporting"] + evidence["contradicting"] + evidence["inconclusive"]
                     if x["trial_key"] not in {b["trial_key"] for b in basis}]
        base = {"label": label, "metric": metric, "context": context, "evidence": evidence,
                "matching_trials": [x["trial_key"] for x in adequate], "basis": basis, "set_aside": set_aside}
        if not adequate:
            if elsewhere:
                return {**base, "decision": "pilot_with_measurement", "expected_effect": None,
                        "reason": "supported only in other contexts (" + ", ".join(x["trial_key"] for x in elsewhere)
                                  + "); transfer to this context is untested"}
            if evidence["inconclusive"] or evidence["contradicting"]:
                return {**base, "decision": "insufficient_evidence", "expected_effect": None,
                        "reason": "only confounded, inconclusive or non-matching trials exist"}
            return {**base, "decision": "no_prior_experience", "expected_effect": None, "reason": "no retained trials"}
        weights = [1 / x["standard_error"] ** 2 for x in adequate]
        pooled = sum(w * x["effect"] for w, x in zip(weights, adequate)) / sum(weights)
        se = math.sqrt(1 / sum(weights))
        interval = [pooled - Z95 * se, pooled + Z95 * se]
        decrease = adequate[0]["desired_direction"] == "decrease"
        good = interval[1] < 0 if decrease else interval[0] > 0
        bad = interval[0] > 0 if decrease else interval[1] < 0
        rois = [x["roi"] for x in adequate if x["verdict"] == "supported" and x.get("roi") is not None]
        expected = {"pooled_effect": round(pooled, 6), "interval_95": [round(v, 6) for v in interval],
                    "trials": len(adequate), "observed_roi": [min(rois), max(rois)] if rois else None}
        if good and not evidence["open_conflicts"]:
            decision, reason = "recommend", "matching-context trials, pooled with their failures, show a benefit"
        elif good:
            decision, reason = "insufficient_evidence", "pooled benefit, but an open outcome conflict awaits review"
        elif bad:
            decision, reason = "do_not_recommend", "matching-context trials show an adverse effect"
        else:
            decision, reason = "do_not_recommend", "matching-context trials show no detectable effect"
        return {**base, "decision": decision, "expected_effect": expected, "reason": reason}

    def recommend(self, *, metric: str, context: dict, candidates: list[str] | None = None,
                  up_to_link_id: int | None = None) -> dict:
        """Recall, then judge every candidate. Proposes; never acts."""
        labels = candidates if candidates is not None else self.labels_for(metric)
        rank = {"recommend": 0, "pilot_with_measurement": 1, "insufficient_evidence": 2,
                "no_prior_experience": 3, "do_not_recommend": 4}
        options = sorted((self.conclusion(lbl, metric, context, up_to_link_id=up_to_link_id) for lbl in labels),
                         key=lambda c: (rank[c["decision"]], -(c["expected_effect"] or {}).get("trials", 0)))
        top = options[0] if options and options[0]["decision"] in ("recommend", "pilot_with_measurement") else None
        return {"schema": SCHEMA, "metric": metric, "context": context, "options": options,
                "choice": top["label"] if top else None, "choice_decision": top["decision"] if top else "no_recommendation",
                "requires_human_approval": True}

    # --- calibration of module baselines -------------------------------------
    CALIBRATION_SOURCE = "axiom_calibration_evaluation"

    def record_calibration(self, evaluation: dict, *, approved: dict | None = None) -> dict:
        """Retain a calibration evaluation; detect when fresh evidence contradicts an approved calibration.

        Calibration evaluations are cumulative or windowed views of the same
        predictions, so they are never pooled with each other; the latest
        qualified one is the conclusion. A contradiction is fresh evidence
        (after the approved calibration's ``learned_through``) whose interval
        excludes the approved value.
        """
        if evaluation.get("schema") != "bean.qcdsm.calibration_evaluation.v1":
            raise ValueError("a bean.qcdsm.calibration_evaluation.v1 result is required")
        hid = hypothesis_id("baseline calibration", evaluation["segment_key"])
        if not get_hypothesis(self.conn, hid):
            persist_hypothesis(self.conn, HypothesisRecord(
                claim_text=f"Predictions for {evaluation['segment_key']} may be consistently off from actual outcomes"[:1000],
                claim_type="hypothesis", session_uuid="axiom-qcdsm", hypothesis_id=hid, evidence_level="hypothetical",
                confidence=0.3, source="axiom decision_predictions",
                falsification_path="95% interval of actual/baseline includes 1 over enough closed predictions",
                resolution_path="bean.learning.intervention_evaluation.evaluate_calibration",
                action_permission="forbidden_for_action"))
        existing = self.conn.execute("SELECT 1 FROM speculative_evidence_links WHERE hypothesis_id=? AND source_id=?",
                                     (hid, evaluation["evaluation_sha256"])).fetchone()
        if existing:
            return {"hypothesis_id": hid, "duplicate": True, "conflict_id": None}
        conflict_id = None
        if approved and evaluation.get("since") and evaluation["verdict"] in ("supported", "no_detectable_effect"):
            lo, hi = evaluation["interval_95"]
            value = approved.get("ratio", approved.get("delta"))
            if not lo <= value <= hi:
                court = ContradictionCourt()
                conflict = ClaimConflict(
                    claim_a_key=f"{hid}:approved:{approved['proposal_id']}",
                    claim_b_key=f"{hid}:fresh:{evaluation['evaluation_sha256'][:16]}",
                    claim_a_id=hid, claim_b_id=approved["proposal_id"], conflict_type=ConflictType.OUTCOME_CONFLICT,
                    severity=0.7, summary=(f"Approved calibration {value} for {evaluation['segment_key']} is outside the "
                                           f"95% interval {evaluation['interval_95']} of {len(evaluation['observations'])} "
                                           f"newer predictions"))
                court.persist_conflict(conflict)
                court.persist_verdict(court.judge(conflict))
                conflict_id = conflict.conflict_id
        polarity = ("contradicts" if conflict_id else
                    {"supported": "supports", "no_detectable_effect": "contradicts"}.get(evaluation["verdict"], "inconclusive"))
        note = {k: evaluation.get(k) for k in ("segment_key", "verdict", "kind", "estimate", "interval_95", "since",
                                               "learned_through", "jobs", "observations", "evaluation_sha256")}
        note["conflict_id"] = conflict_id
        self.conn.execute("INSERT INTO speculative_evidence_links(link_id,hypothesis_id,source_type,source_id,polarity,note) "
                          "VALUES(?,?,?,?,?,?)",
                          ("lnk_" + evaluation["evaluation_sha256"][:16], hid, self.CALIBRATION_SOURCE,
                           evaluation["evaluation_sha256"], polarity, json.dumps(note, sort_keys=True)))
        self.conn.commit()
        status = "contradicted" if conflict_id else {"supports": "strengthened", "contradicts": "weakened"}.get(polarity)
        if status and get_hypothesis(self.conn, hid)["status"] != status:
            record_review(self.conn, hid, reviewer="bean.experiential_judgment", review_type="calibration_update",
                          new_status=status, notes=f"{evaluation['verdict']}; conflict {conflict_id}")
        return {"hypothesis_id": hid, "duplicate": False, "conflict_id": conflict_id, "polarity": polarity}

    def calibration_history(self, segment_key: str) -> list[dict]:
        hid = hypothesis_id("baseline calibration", segment_key)
        return [{"polarity": r["polarity"], **json.loads(r["note"])} for r in self.conn.execute(
            "SELECT polarity, note FROM speculative_evidence_links WHERE hypothesis_id=? AND source_type=? ORDER BY id",
            (hid, self.CALIBRATION_SOURCE))]

    # --- challenge ---------------------------------------------------------
    def challenge_adjustment(self, *, adjustment_ref: str, revision: str, conflict_id: str, summary: str) -> dict:
        """Block re-applying a forecast adjustment built on a contradicted conclusion."""
        gate = ChallengeGate()
        return gate.review(Proposal(action="apply_forecast_adjustment", target=adjustment_ref, revision=revision,
                                    summary=summary),
                           [{"kind": "conflict", "evidence_refs": [f"claim_conflict:{conflict_id}"],
                             "reason": "A later matching-context trial contradicts the conclusion this adjustment rests on"}])
