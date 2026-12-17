"""Brain 0.13 speculative engine."""

from .discipline import run_full_discipline_check
from .hypothesis import HypothesisRecord
from .hypothesis_store import (add_evidence_link, count_by_status, get_hypothesis, init_speculation_schema,
                               list_open_hypotheses, persist_hypothesis, record_review, set_epistemic_state,
                               update_hypothesis_status)

# Evidence level -> (status, action permission without / with supervisor approval).
# Promotion never bypasses review for action: only supervisor approval reaches
# "may_recommend". Evidence alone can always raise or lower a hypothesis; the
# action-permission check guards *acting*, not the bookkeeping of evidence.
_PROMOTION_POLICY = {
    "observed": ("resolved", "requires_supervisor_review", "may_recommend"),
    "strongly_supported": ("strengthened", "requires_supervisor_review", "may_recommend"),
    "supported": ("strengthened", "may_observe", "may_recommend"),
    "weakly_supported": ("open", "may_ask_question", "may_ask_question"),
    "speculative": ("open", "thought_only", "thought_only"),
    "hypothetical": ("open", "thought_only", "thought_only"),
    "unknown": ("open", "thought_only", "thought_only"),
    "contradicted": ("contradicted", "forbidden_for_action", "forbidden_for_action"),
}
_EVIDENCE_RANK = {k: i for i, k in enumerate(("contradicted", "unknown", "hypothetical", "speculative",
                                              "weakly_supported", "supported", "strongly_supported", "observed"))}


class SpeculativeEngine:
    def __init__(self, conn=None):
        self.conn = init_speculation_schema(conn)

    def classify_claim(self, text: str) -> dict:
        low = (text or "").lower()
        if "if " in low or "would have" in low: ct = "counterfactual"
        elif "will likely" in low or "probably" in low: ct = "prediction"
        # "it is possible" / "may be" were the pending Brain 0.13 fix (only "it's possible that" was caught).
        elif any(p in low for p in ("might", "could", "possibly", "it is possible", "it's possible",
                                    "may be", "maybe", "perhaps")): ct = "speculation"
        elif "suggests" in low or "implies" in low: ct = "inference"
        else: ct = "unknown"
        return {"claim_type": ct, "confidence": 0.35}

    def create_hypothesis(self, session_uuid: str, claim_text: str, claim_type=None, evidence_level="unknown", confidence=0.3, source="unknown", action_permission=None, **kwargs) -> dict:
        if claim_type is None:
            found = self.classify_claim(claim_text)
            claim_type = found["claim_type"]
            confidence = found["confidence"]
        rec = HypothesisRecord(claim_text=claim_text, claim_type=claim_type, session_uuid=session_uuid, evidence_level=evidence_level, confidence=confidence, source=source, action_permission=action_permission)
        report = run_full_discipline_check(claim_text, rec.claim_type, rec.evidence_level, rec.action_permission)
        if not report["valid"]:
            raise ValueError(str(report["failures"]))
        hid = persist_hypothesis(self.conn, rec)
        return {"ok": True, "hypothesis_id": hid, "record": rec.to_dict()}

    def review_hypothesis(self, hypothesis_id: str, reviewer="system", review_type="automated", notes="") -> dict:
        rid = record_review(self.conn, hypothesis_id, reviewer, review_type, None, notes)
        return {"ok": True, "review_id": rid, "hypothesis_id": hypothesis_id}

    def compare_hypotheses(self, hypothesis_ids: list[str]) -> dict:
        """Rank by evidence level, then supporting minus contradicting evidence, then confidence."""
        rows = [get_hypothesis(self.conn, h) for h in hypothesis_ids]
        missing = [h for h, r in zip(hypothesis_ids, rows) if r is None]
        rows = [r for r in rows if r is not None]
        ranked = sorted(rows, key=lambda r: (-_EVIDENCE_RANK.get(r["evidence_level"], 1),
                                             -(len(r["supporting_evidence"]) - len(r["contradicting_evidence"])),
                                             -r["confidence"], r["hypothesis_id"]))
        return {"ok": True, "ranked_hypothesis_ids": [r["hypothesis_id"] for r in ranked],
                "compared": len(rows), "unknown_ids": missing,
                "basis": "evidence_level, net evidence links, confidence"}

    def build_speculative_summary(self, session_uuid: str) -> dict:
        return {"open_hypotheses": list_open_hypotheses(self.conn, session_uuid=session_uuid, limit=10), "counts_by_status": count_by_status(self.conn), "unresolved_count": count_by_status(self.conn).get("open", 0)}

    def promote_or_demote_hypothesis(self, hypothesis_id: str, supervisor_approved: bool = False, *,
                                     evidence_level: str | None = None, supporting=(), contradicting=(),
                                     confidence: float | None = None, reviewer: str = "system",
                                     notes: str = "") -> dict:
        """Move a hypothesis up or down on evidence and PERSIST it (the pending Brain 0.13 fix).

        Evidence links are stored; status and action permission follow
        ``_PROMOTION_POLICY``. Without new evidence the level is unchanged and
        only supervisor approval can change the permission.
        """
        current = get_hypothesis(self.conn, hypothesis_id)
        if current is None:
            raise ValueError("unknown hypothesis")
        for ref in supporting:
            add_evidence_link(self.conn, hypothesis_id, ref.get("source_type", "unknown"), ref.get("source_id"),
                              "supporting", ref.get("note", ""))
        for ref in contradicting:
            add_evidence_link(self.conn, hypothesis_id, ref.get("source_type", "unknown"), ref.get("source_id"),
                              "contradicting", ref.get("note", ""))
        level = evidence_level or current["evidence_level"]
        if level not in _PROMOTION_POLICY:
            raise ValueError("invalid evidence level")
        status, permission, approved_permission = _PROMOTION_POLICY[level]
        permission = approved_permission if supervisor_approved else permission
        if current["status"] in ("superseded", "archived"):
            raise ValueError("cannot promote a superseded or archived hypothesis")
        updated = set_epistemic_state(self.conn, hypothesis_id, evidence_level=level, action_permission=permission,
                                      confidence=current["confidence"] if confidence is None else confidence,
                                      status=status)
        direction = ("promoted" if _EVIDENCE_RANK[level] > _EVIDENCE_RANK.get(current["evidence_level"], 1)
                     else "demoted" if _EVIDENCE_RANK[level] < _EVIDENCE_RANK.get(current["evidence_level"], 1)
                     else "unchanged_level")
        rid = record_review(self.conn, hypothesis_id, reviewer, "promotion", None,
                            f"{direction}: {current['evidence_level']} -> {level}; {notes}".strip("; "))
        return {"ok": True, "hypothesis_id": hypothesis_id, "direction": direction,
                "previous": {k: current[k] for k in ("evidence_level", "status", "action_permission")},
                "new_action_permission": updated["action_permission"], "status": updated["status"],
                "evidence_level": updated["evidence_level"], "review_id": rid,
                "supporting_links": len(updated["supporting_evidence"]),
                "contradicting_links": len(updated["contradicting_evidence"])}
