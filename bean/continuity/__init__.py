"""BEAN Lifelong Continuity — P0 slice (experimental).

Evidence-qualified, owner-controlled persistent memory with mandatory recall
before reasoning, authenticated interaction vessels, sealed storage with real
deletion, and portable, model-independent export/restore.

Status: experimental. All qualification evidence is synthetic; no human
outcome is claimed. See docs/continuity/README.md.
"""
from .consolidation import consolidate, consolidate_pending, correct, remember, submit
from .model import Assertion, Domain, Kind, SourceClass, Status, Verification
from .portable import deletion_ledger, export_store, restore
from .recall import RecallGate, RecallPacket, Response, continuity_kpis, preflight
from .store import AccessDenied, ContinuityStore, VesselAuthError, VesselSession

__all__ = [
    "AccessDenied", "Assertion", "ContinuityStore", "Domain", "Kind", "RecallGate", "RecallPacket",
    "Response", "SourceClass", "Status", "Verification", "VesselAuthError", "VesselSession",
    "consolidate", "consolidate_pending", "continuity_kpis", "correct", "deletion_ledger",
    "export_store", "preflight", "remember", "restore", "submit",
]
