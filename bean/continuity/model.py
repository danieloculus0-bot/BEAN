"""Typed vocabulary for continuity records: domains, kinds, provenance, status."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class SourceClass(str, Enum):
    """Where an assertion came from. Order is NOT a trust ranking by itself."""
    FIRSTHAND_OBSERVATION = "firsthand_observation"   # a vessel sensed/recorded it directly
    USER_REPORTED = "user_reported"                   # the owner said so
    THIRD_PARTY_TESTIMONY = "third_party_testimony"   # someone else said so
    INFERENCE = "inference"                           # derived by reasoning, not observed
    INDEPENDENTLY_VERIFIED = "independently_verified"  # checked against an external record


class Domain(str, Enum):
    PERSONAL = "personal"
    PROFESSIONAL = "professional"
    FINANCE = "finance"
    HEALTH = "health"
    RELATIONSHIPS = "relationships"
    EDUCATION = "education"
    HOUSEHOLD = "household"
    CREATIVE = "creative"
    DEVELOPMENT = "development"


# Domains that may not be stored at all without an explicit owner authorization.
CONSENT_REQUIRED = frozenset({Domain.HEALTH, Domain.FINANCE, Domain.RELATIONSHIPS})


class Kind(str, Enum):
    EXPERIENCE = "experience"
    SKILL = "skill"
    KNOWLEDGE = "knowledge"
    RELATIONSHIP = "relationship"
    PREFERENCE = "preference"
    VALUE = "value"
    DECISION = "decision"
    MEDIA_REF = "media_ref"
    ROUTINE = "routine"
    PROFESSIONAL = "professional"
    GOAL = "goal"
    COMMITMENT = "commitment"
    HEALTH = "health"
    EMOTIONAL_ASSOCIATION = "emotional_association"
    STRATEGY = "strategy"


class Status(str, Enum):
    ACTIVE = "active"
    CONTESTED = "contested"      # competing interpretations preserved, none chosen
    SUPERSEDED = "superseded"    # true earlier, replaced by a later state (moved house)
    CORRECTED = "corrected"      # owner said it was wrong
    DELETED = "deleted"          # key destroyed; content unrecoverable


class Verification(str, Enum):
    INFERRED = "inferred"
    UNVERIFIED = "unverified"
    CORROBORATED = "corroborated"   # >= 2 independent sources agree
    VERIFIED = "verified"           # independent verification evidence attached


BASE_CONFIDENCE = {
    SourceClass.INDEPENDENTLY_VERIFIED: 0.95,
    SourceClass.FIRSTHAND_OBSERVATION: 0.80,
    SourceClass.USER_REPORTED: 0.70,
    SourceClass.THIRD_PARTY_TESTIMONY: 0.50,
    SourceClass.INFERENCE: 0.35,
}
CORROBORATION_STEP = 0.08
UNVERIFIED_CEILING = 0.90


@dataclass
class Assertion:
    """One incoming claim. Enters the candidate layer, never Main directly."""
    subject: str                     # structured key, e.g. "preference.morning_drink"
    value: str
    domain: Domain
    kind: Kind
    source_class: SourceClass
    source_id: str                   # who asserted it (owner, a named third party, a sensor)
    observed_at: Optional[str] = None
    valid_from: Optional[str] = None
    reasoning: str = ""              # for decisions: why
    evidence_refs: list[str] = field(default_factory=list)
    supersedes_prior: bool = False   # a real change over time, not a contradiction
    verifier_ref: Optional[str] = None  # required for INDEPENDENTLY_VERIFIED

    def __post_init__(self):
        self.domain = Domain(self.domain)
        self.kind = Kind(self.kind)
        self.source_class = SourceClass(self.source_class)
        for name in ("subject", "value", "source_id"):
            v = getattr(self, name)
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"{name} is required")
        self.subject = self.subject.strip().casefold()
        if len(self.subject) > 160 or len(self.value) > 8000:
            raise ValueError("subject or value too long")
        if self.source_class is SourceClass.INDEPENDENTLY_VERIFIED and not self.verifier_ref:
            raise ValueError("independently_verified assertions need a verifier_ref")


def normalize_value(value: str) -> str:
    return " ".join(value.casefold().split())
