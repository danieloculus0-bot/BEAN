"""Candidate layer → qualification → Human Memory Main.

Rules, in order (each outcome is recorded with a content-free reason):

1. Only an authenticated, still-unrevoked vessel may submit or consolidate.
2. Domains that need consent (health, finance, relationships) are refused
   until the owner grants it.
3. A value the owner already corrected for that subject is refused, so a
   correction stays corrected however often the old claim is repeated.
4. Same subject + same value from the SAME source is a repeat: counted, but
   it adds no confidence and no corroboration.
5. Same subject + same value from a DIFFERENT source is corroboration.
   Corroboration is not verification; only ``independently_verified``
   evidence with a verifier reference sets ``verified``.
6. A different value is never silently overwritten. It is either an
   explicit change over time (``supersedes_prior`` from the owner, a firsthand
   observation or verified evidence) or a preserved conflict.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from typing import Optional

from . import seal as _seal
from .model import (BASE_CONFIDENCE, CORROBORATION_STEP, UNVERIFIED_CEILING, Assertion,
                    SourceClass, Status, Verification, normalize_value)
from .store import ContinuityStore, VesselAuthError, VesselSession, now_iso

_CHANGE_OVER_TIME_SOURCES = {SourceClass.USER_REPORTED, SourceClass.FIRSTHAND_OBSERVATION,
                             SourceClass.INDEPENDENTLY_VERIFIED}


def submit(store: ContinuityStore, session: VesselSession, assertion: Assertion) -> str:
    vessel_id = store.check_session(session)
    candidate_id = "cand_" + uuid.uuid4().hex
    payload = json.dumps(asdict(assertion), default=str, sort_keys=True).encode()
    with store.conn:
        store.conn.execute(
            "INSERT INTO candidates(candidate_id,vessel_id,submitted_at,state,payload_sealed) "
            "VALUES (?,?,?,'pending',?)",
            (candidate_id, vessel_id, now_iso(), _seal.seal(store._master, payload, candidate_id.encode())))
    store._audit("candidate_submitted", vessel_id, candidate_id, {"domain": assertion.domain.value})
    return candidate_id


def _source_entry(a: Assertion, vessel_id: str) -> dict:
    return {"source_id": a.source_id, "source_class": a.source_class.value,
            "observed_at": a.observed_at, "vessel_id": vessel_id, "verifier_ref": a.verifier_ref}


def _initial_verification(cls: SourceClass) -> str:
    if cls is SourceClass.INDEPENDENTLY_VERIFIED:
        return Verification.VERIFIED.value
    if cls is SourceClass.INFERENCE:
        return Verification.INFERRED.value
    return Verification.UNVERIFIED.value


def _new_record(store, a: Assertion, vessel_id: str, status: str, note: Optional[str] = None,
                correction_of: Optional[str] = None) -> str:
    payload = {"subject": a.subject, "value": a.value, "reasoning": a.reasoning,
               "evidence_refs": list(a.evidence_refs)[:20], "sources": [_source_entry(a, vessel_id)],
               "notes": [note] if note else []}
    record_id = store._insert_record(
        subject=a.subject, value_norm=normalize_value(a.value), domain=a.domain.value, kind=a.kind.value,
        status=status, verification=_initial_verification(a.source_class),
        confidence=BASE_CONFIDENCE[a.source_class], payload=payload,
        valid_from=a.valid_from or a.observed_at, correction_of=correction_of)
    with store.conn:
        store.conn.execute(
            "INSERT INTO assertions(record_id,source_blind,source_class,vessel_id,first_at,repeat_count) "
            "VALUES (?,?,?,?,?,1)",
            (record_id, store.blind("source", a.source_id), a.source_class.value, vessel_id, now_iso()))
    return record_id


def _corroborate(store, record: dict, a: Assertion, vessel_id: str) -> str:
    rid = record["record_id"]
    src = store.blind("source", a.source_id)
    existing = store.conn.execute("SELECT 1 FROM assertions WHERE record_id=? AND source_blind=?",
                                  (rid, src)).fetchone()
    if existing:
        with store.conn:
            store.conn.execute("UPDATE assertions SET repeat_count=repeat_count+1 "
                               "WHERE record_id=? AND source_blind=?", (rid, src))
        store.metric("repeat_assertion_ignored", {"record_id": rid})
        return "repeat_no_new_evidence"
    with store.conn:
        store.conn.execute(
            "INSERT INTO assertions(record_id,source_blind,source_class,vessel_id,first_at,repeat_count) "
            "VALUES (?,?,?,?,?,1)", (rid, src, a.source_class.value, vessel_id, now_iso()))
    classes = [SourceClass(r["source_class"]) for r in store.conn.execute(
        "SELECT source_class FROM assertions WHERE record_id=?", (rid,))]
    if SourceClass.INDEPENDENTLY_VERIFIED in classes:
        verification, confidence = Verification.VERIFIED.value, BASE_CONFIDENCE[SourceClass.INDEPENDENTLY_VERIFIED]
    else:
        non_inference = [c for c in classes if c is not SourceClass.INFERENCE]
        verification = (Verification.CORROBORATED.value if len(classes) >= 2 and non_inference
                        else record["verification"])
        best = max(BASE_CONFIDENCE[c] for c in classes)
        confidence = min(UNVERIFIED_CEILING, best + CORROBORATION_STEP * (len(classes) - 1))
    payload = {k: record[k] for k in ("subject", "value", "reasoning", "evidence_refs", "sources", "notes")}
    payload["sources"] = payload["sources"] + [_source_entry(a, vessel_id)]
    payload["evidence_refs"] = (payload["evidence_refs"] + list(a.evidence_refs))[:20]
    store._update_payload(rid, payload)
    with store.conn:
        store.conn.execute("UPDATE records SET verification=?, confidence=? WHERE record_id=?",
                           (verification, confidence, rid))
    return "corroborated" if verification != Verification.VERIFIED.value else "verified"


def consolidate(store: ContinuityStore, candidate_id: str) -> dict:
    row = store.conn.execute("SELECT * FROM candidates WHERE candidate_id=?", (candidate_id,)).fetchone()
    if row is None or row["state"] != "pending":
        raise ValueError("no pending candidate with that id")
    vessel = store.conn.execute("SELECT revoked_at FROM vessels WHERE vessel_id=?", (row["vessel_id"],)).fetchone()
    a = Assertion(**json.loads(_seal.open_sealed(store._master, row["payload_sealed"], candidate_id.encode())))
    vessel_id = row["vessel_id"]
    decision: dict = {"candidate_id": candidate_id}

    def finish(state: str, outcome: str, **extra) -> dict:
        decision.update(outcome=outcome, state=state, **extra)
        with store.conn:  # content lives only in the record (or nowhere, if rejected)
            store.conn.execute("UPDATE candidates SET state=?, decision_json=?, payload_sealed=NULL "
                               "WHERE candidate_id=?", (state, json.dumps(decision, sort_keys=True), candidate_id))
        store._audit("candidate_" + state, vessel_id, candidate_id,
                     {k: v for k, v in decision.items() if k != "candidate_id"})
        return decision

    if vessel is None or vessel["revoked_at"]:
        return finish("rejected", "vessel_revoked")
    if not store.domain_allowed(a.domain):
        store.metric("consent_block", {"domain": a.domain.value})
        return finish("rejected", "consent_required", domain=a.domain.value)
    if store.conn.execute("SELECT 1 FROM corrected_values WHERE subject_blind=? AND value_blind=?",
                          (store.blind("subject", a.subject),
                           store.blind("value", a.subject + "\x1f" + normalize_value(a.value)))).fetchone():
        store.metric("corrected_value_resubmitted", {})
        return finish("rejected", "previously_corrected")

    existing = store.records_for_subject(a.subject)
    same = [r for r in existing if normalize_value(r["value"]) == normalize_value(a.value)]
    if same:
        outcome = _corroborate(store, same[0], a, vessel_id)
        return finish("consolidated", outcome, record_id=same[0]["record_id"])
    if not existing:
        rid = _new_record(store, a, vessel_id, Status.ACTIVE.value)
        return finish("consolidated", "new_memory", record_id=rid)

    if a.supersedes_prior and a.source_class in _CHANGE_OVER_TIME_SOURCES:
        rid = _new_record(store, a, vessel_id, Status.ACTIVE.value)
        with store.conn:
            for r in existing:
                store.conn.execute("UPDATE records SET status='superseded', superseded_by=?, updated_at=? "
                                   "WHERE record_id=?", (rid, now_iso(), r["record_id"]))
        return finish("consolidated", "superseded_prior", record_id=rid,
                      superseded=[r["record_id"] for r in existing])

    # Conflict: keep every interpretation. A weaker source records dissent
    # without demoting a stronger established record.
    strength = BASE_CONFIDENCE[a.source_class]
    demote = [r for r in existing if r["status"] == "active"
              and r["verification"] != Verification.VERIFIED.value and strength >= r["confidence"] - 0.05]
    rid = _new_record(store, a, vessel_id, Status.CONTESTED.value, note="conflicts_with_established")
    with store.conn:
        for r in demote:
            store.conn.execute("UPDATE records SET status='contested', updated_at=? WHERE record_id=?",
                               (now_iso(), r["record_id"]))
    store.metric("contradiction_detected", {"record_id": rid})
    return finish("consolidated", "conflict_preserved", record_id=rid,
                  conflicting=[r["record_id"] for r in existing],
                  established_demoted=[r["record_id"] for r in demote])


def consolidate_pending(store: ContinuityStore) -> list[dict]:
    ids = [r["candidate_id"] for r in store.conn.execute(
        "SELECT candidate_id FROM candidates WHERE state='pending' ORDER BY submitted_at")]
    return [consolidate(store, cid) for cid in ids]


def remember(store: ContinuityStore, session: VesselSession, assertion: Assertion) -> dict:
    """Submit + consolidate in one step (the common interactive path)."""
    return consolidate(store, submit(store, session, assertion))


def correct(store: ContinuityStore, record_id: str, new_value: Optional[str], *, reason: str) -> dict:
    """Owner correction. The wrong value is marked corrected and blocked from returning.

    ``new_value=None`` marks the record wrong without asserting a replacement.
    Other contested interpretations of the same subject are resolved too.
    """
    old = store.read_record(record_id)
    if old is None or not old.get("content_available"):
        raise ValueError("record not found or already deleted")
    subject = old["subject"]
    with store.conn:
        store.conn.execute("INSERT OR IGNORE INTO corrected_values(subject_blind,value_blind) VALUES (?,?)",
                           (store.blind("subject", subject),
                            store.blind("value", subject + "\x1f" + normalize_value(old["value"]))))
        store.conn.execute("UPDATE records SET status='corrected', updated_at=? WHERE record_id=?",
                           (now_iso(), record_id))
    result = {"corrected": record_id, "replacement": None}
    if new_value is not None:
        a = Assertion(subject=subject, value=new_value, domain=old["domain"], kind=old["kind"],
                      source_class=SourceClass.USER_REPORTED, source_id="owner", reasoning=reason)
        siblings = store.records_for_subject(subject)
        same = [r for r in siblings if normalize_value(r["value"]) == normalize_value(new_value)]
        if same:
            rid = same[0]["record_id"]
            _corroborate(store, same[0], a, "owner")
            with store.conn:
                store.conn.execute("UPDATE records SET status='active' WHERE record_id=?", (rid,))
        else:
            rid = _new_record(store, a, "owner", Status.ACTIVE.value, correction_of=record_id)
        for r in siblings:
            if r["record_id"] != rid and r["status"] == "contested":
                with store.conn:
                    store.conn.execute("UPDATE records SET status='corrected' WHERE record_id=?", (r["record_id"],))
                    store.conn.execute("INSERT OR IGNORE INTO corrected_values VALUES (?,?)",
                                       (store.blind("subject", subject),
                                        store.blind("value", subject + "\x1f" + normalize_value(r["value"]))))
        result["replacement"] = rid
    store._audit("record_corrected", "owner", record_id, {"replacement": result["replacement"]})
    return result
