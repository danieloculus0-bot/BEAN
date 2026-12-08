"""Mandatory recall before reasoning.

``RecallGate.run`` is the only path this package offers from a task to a
responder (any model, rule engine, or human UI). It:

1. builds a recall packet from established memory before the responder runs;
2. hands the packet to the responder, which may be swapped freely;
3. reviews the response for redundant questions, re-announced
   "discoveries", and assertions that contradict established decisions;
4. records each violation as a metric so continuity failures are measurable.

Matching is lexical and structural over a blind index — no embeddings, no
model. That keeps recall identical across model replacement and offline, and
it means recall quality is bounded by word overlap. Semantic matching is NOT
claimed.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional

from .model import normalize_value
from .store import AccessDenied, ContinuityStore, VesselSession, now_iso, tokens

ESTABLISHED_MIN_CONFIDENCE = 0.6


@dataclass
class RecallPacket:
    packet_id: str
    task: str
    principal: str
    purpose: Optional[str]
    established: list[dict] = field(default_factory=list)   # active records
    contested: list[dict] = field(default_factory=list)     # competing interpretations
    history: list[dict] = field(default_factory=list)       # superseded (time-ordered)
    decisions: list[dict] = field(default_factory=list)     # established decisions + reasoning
    unmatched_terms: list[str] = field(default_factory=list)  # missing-context signal
    withheld_domains: list[str] = field(default_factory=list)
    core_claims: list[dict] = field(default_factory=list)   # BEAN Core world claims (owner only)
    recall_confidence: float = 0.0
    created_at: str = ""
    method: str = "blind_index_lexical_v1"

    def known_subjects(self) -> dict[str, dict]:
        return {r["subject"]: r for r in self.established}

    def summary_lines(self) -> list[str]:
        """Plain text for a responder prompt. Marks status and evidence honestly."""
        lines = []
        for r in self.established:
            lines.append(f"[established {r['verification']} conf={r['confidence']:.2f}] {r['subject']}: {r['value']}")
        for r in self.contested:
            lines.append(f"[CONTESTED — do not treat as settled] {r['subject']}: {r['value']}")
        for r in self.history:
            lines.append(f"[earlier, superseded] {r['subject']}: {r['value']} (from {r.get('valid_from')})")
        if self.unmatched_terms:
            lines.append("[no established memory for] " + ", ".join(self.unmatched_terms))
        return lines


def _public(r: dict) -> dict:
    keep = ("record_id", "subject", "value", "reasoning", "domain", "kind", "status", "verification",
            "confidence", "valid_from", "independent_sources", "total_assertions", "evidence_refs")
    out = {k: r.get(k) for k in keep}
    out["source_classes"] = sorted({s["source_class"] for s in r.get("sources", [])})
    return out


def preflight(store: ContinuityStore, task: str, *, session: Optional[VesselSession] = None,
              principal: Optional[str] = None, purpose: Optional[str] = None,
              limit: int = 12, include_history: bool = True,
              core_conn=None) -> RecallPacket:
    """Retrieve what is already established before anything reasons about ``task``.

    Exactly one of ``session`` (an owner's authenticated vessel) or
    ``principal`` + ``purpose`` (an app with grants) identifies the reader.
    """
    if (session is None) == (principal is None):
        raise ValueError("give either a vessel session or an app principal")
    if session is not None:
        reader = "owner"
        store.check_session(session)
    else:
        reader = principal
        if not purpose:
            raise AccessDenied("apps must state a purpose")
    allowed = store.readable_domains(reader, purpose)
    q = tokens(task)
    hits = store.candidate_record_ids(q)
    packet = RecallPacket("rcl_" + uuid.uuid4().hex[:16], task, reader, purpose, created_at=now_iso())
    matched_terms: set[str] = set()
    withheld: set[str] = set()
    ranked = []
    for rid, score in hits.items():
        rec = store.read_record(rid)
        if rec is None or not rec.get("content_available"):
            continue
        if rec["domain"] not in allowed:
            withheld.add(rec["domain"])
            continue
        if rec["status"] in ("corrected", "deleted"):
            continue
        rec_tokens = set(tokens(rec["subject"] + " " + rec["value"] + " " + rec.get("reasoning", "")))
        matched_terms |= rec_tokens & set(q)
        ranked.append((score, rec["confidence"], rec["updated_at"], rec))
    ranked.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    for _, _, _, rec in ranked[:limit * 2]:
        pub = _public(rec)
        if rec["status"] == "active":
            if len(packet.established) < limit:
                packet.established.append(pub)
                if rec["kind"] == "decision":
                    packet.decisions.append(pub)
        elif rec["status"] == "contested":
            packet.contested.append(pub)
        elif rec["status"] == "superseded" and include_history:
            packet.history.append(pub)
    packet.history.sort(key=lambda r: r.get("valid_from") or "")
    packet.unmatched_terms = [t for t in q if t not in matched_terms]
    # Withheld domains are named only to the owner; an app learns nothing about them.
    packet.withheld_domains = sorted(withheld) if reader == "owner" else []
    if core_conn is not None and reader == "owner":
        # Reuse BEAN Core's existing focused recall over versioned world claims.
        from bean.memory.focused_recall import recall_focused_claims
        packet.core_claims = recall_focused_claims(core_conn, task, limit=6)
    if packet.established:
        coverage = 1 - len(packet.unmatched_terms) / max(1, len(q))
        packet.recall_confidence = round(coverage * max(r["confidence"] for r in packet.established), 3)
    store.metric("preflight", {"packet_id": packet.packet_id, "reader": reader,
                               "established": len(packet.established), "contested": len(packet.contested)})
    if reader != "owner":
        store._audit("app_recall", reader, packet.packet_id,
                     {"purpose": purpose, "domains": sorted(allowed), "returned": len(packet.established)})
    return packet


@dataclass
class Response:
    """What a responder returns. Structured fields are what the gate can check."""
    text: str
    questions: list[dict] = field(default_factory=list)      # {"subject": ..., "text": ...}
    new_findings: list[dict] = field(default_factory=list)   # {"subject": ..., "value": ...}
    assertions: list[dict] = field(default_factory=list)     # {"subject": ..., "value": ...}


@dataclass
class GateResult:
    packet: RecallPacket
    response: Response
    violations: list[dict]
    responder: str

    @property
    def clean(self) -> bool:
        return not self.violations


class RecallGate:
    """Wraps any responder so it cannot run without recall, and audits what it says."""

    def __init__(self, store: ContinuityStore):
        self.store = store

    def review(self, packet: RecallPacket, response: Response) -> list[dict]:
        known = packet.known_subjects()
        contested_subjects = {r["subject"] for r in packet.contested}
        violations = []
        for q in response.questions:
            subj = (q.get("subject") or "").strip().casefold()
            rec = known.get(subj)
            if rec and rec["confidence"] >= ESTABLISHED_MIN_CONFIDENCE and subj not in contested_subjects:
                violations.append({"type": "redundant_question", "subject": subj, "record_id": rec["record_id"]})
        for f in response.new_findings:
            subj = (f.get("subject") or "").strip().casefold()
            rec = known.get(subj)
            if rec and normalize_value(rec["value"]) == normalize_value(str(f.get("value", ""))):
                violations.append({"type": "rediscovery", "subject": subj, "record_id": rec["record_id"]})
        for s in response.assertions:
            subj = (s.get("subject") or "").strip().casefold()
            rec = known.get(subj)
            if rec and normalize_value(rec["value"]) != normalize_value(str(s.get("value", ""))):
                kind = "contradicts_established_decision" if rec["kind"] == "decision" else "contradicts_established"
                violations.append({"type": kind, "subject": subj, "record_id": rec["record_id"]})
        for v in violations:
            self.store.metric(v["type"], {"packet_id": packet.packet_id, "record_id": v["record_id"]})
        return violations

    def run(self, task: str, responder: Callable[[str, RecallPacket], Response], *,
            session: Optional[VesselSession] = None, principal: Optional[str] = None,
            purpose: Optional[str] = None, responder_name: str = "unnamed", core_conn=None) -> GateResult:
        packet = preflight(self.store, task, session=session, principal=principal, purpose=purpose,
                           core_conn=core_conn)
        response = responder(task, packet)
        if not isinstance(response, Response):
            raise TypeError("responder must return a recall.Response")
        return GateResult(packet, response, self.review(packet, response), responder_name)


def continuity_kpis(store: ContinuityStore) -> dict:
    """Counts behind the spec's continuity KPIs. Simulation-only until real use."""
    c = store.metric_counts()
    pre = c.get("preflight", 0)
    bad = sum(c.get(k, 0) for k in ("redundant_question", "rediscovery",
                                     "contradicts_established", "contradicts_established_decision"))
    return {
        "preflights": pre,
        "redundant_questions": c.get("redundant_question", 0),
        "rediscoveries": c.get("rediscovery", 0),
        "contradictions_of_established": c.get("contradicts_established", 0)
        + c.get("contradicts_established_decision", 0),
        "continuity_violation_rate": round(bad / pre, 4) if pre else None,
        "repeat_assertions_ignored": c.get("repeat_assertion_ignored", 0),
        "contradictions_detected_on_intake": c.get("contradiction_detected", 0),
        "corrected_values_rejected": c.get("corrected_value_resubmitted", 0),
        "consent_blocks": c.get("consent_block", 0),
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "evidence_class": "synthetic_or_live_unlabeled",
    }
