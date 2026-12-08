"""Sealed, versioned, owner-controlled continuity store (Human Memory Main).

One SQLite file per owner. Content (subjects, values, reasoning, evidence
references, source identities) is sealed per record; the database holds only
blinded index tokens and coarse metadata (domain, kind, status, timestamps).

What this module guarantees for callers that use it:
* nothing reaches Main without passing ``consolidation.consolidate``;
* every mutation lands in a hash-chained, content-free audit log;
* deletion destroys the record key, so content cannot be recovered from this
  database, its exports, or a restored backup that replays tombstones;
* only authenticated, unrevoked interaction vessels can submit candidates;
* apps (e.g. AXIOM modules) read only domains they hold a live grant for.

It does not authenticate the *truth* of any memory, and it cannot stop a
person with the passphrase and the file from reading their own data.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from . import seal as _seal
from .model import CONSENT_REQUIRED, Domain

SCHEMA_VERSION = 1
SESSION_SECONDS = 12 * 3600
CHALLENGE_SECONDS = 120

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vessels (
    vessel_id TEXT PRIMARY KEY, label TEXT NOT NULL, kind TEXT NOT NULL,
    secret_sealed BLOB NOT NULL, registered_at TEXT NOT NULL, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS challenges (
    challenge TEXT PRIMARY KEY, vessel_id TEXT NOT NULL, issued_at REAL NOT NULL,
    used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS consents (
    domain TEXT PRIMARY KEY, granted INTEGER NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants (
    grant_id TEXT PRIMARY KEY, principal TEXT NOT NULL, domain TEXT NOT NULL,
    purpose TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS candidates (
    candidate_id TEXT PRIMARY KEY, vessel_id TEXT NOT NULL, submitted_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','consolidated','rejected')),
    decision_json TEXT, payload_sealed BLOB);
CREATE TABLE IF NOT EXISTS records (
    record_id TEXT PRIMARY KEY, subject_blind TEXT NOT NULL, value_blind TEXT NOT NULL,
    domain TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
    verification TEXT NOT NULL, confidence REAL NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, valid_from TEXT,
    superseded_by TEXT, correction_of TEXT, payload_sealed BLOB);
CREATE INDEX IF NOT EXISTS idx_records_subject ON records(subject_blind, status);
CREATE TABLE IF NOT EXISTS record_keys (record_id TEXT PRIMARY KEY, wrapped BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS assertions (
    record_id TEXT NOT NULL, source_blind TEXT NOT NULL, source_class TEXT NOT NULL,
    vessel_id TEXT NOT NULL, first_at TEXT NOT NULL, repeat_count INTEGER NOT NULL,
    PRIMARY KEY (record_id, source_blind));
CREATE TABLE IF NOT EXISTS token_index (
    token TEXT NOT NULL, record_id TEXT NOT NULL, PRIMARY KEY (token, record_id));
CREATE TABLE IF NOT EXISTS corrected_values (
    subject_blind TEXT NOT NULL, value_blind TEXT NOT NULL,
    PRIMARY KEY (subject_blind, value_blind));
CREATE TABLE IF NOT EXISTS tombstones (record_id TEXT PRIMARY KEY, deleted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
    detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, action TEXT NOT NULL,
    actor TEXT NOT NULL, target TEXT NOT NULL, detail TEXT NOT NULL,
    prev_hash TEXT NOT NULL, entry_hash TEXT NOT NULL);
"""

_STOP = frozenset({
    "the", "and", "for", "are", "was", "were", "what", "where", "when", "which",
    "who", "why", "how", "does", "did", "you", "your", "with", "about", "from",
    "that", "this", "have", "has", "had", "should", "would", "could", "can",
    "please", "tell", "into", "just", "they", "them", "their", "there", "our",
    "any", "all", "not", "but", "its", "it's", "will", "been",
})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]{3,}", text.casefold().replace("_", " ").replace(".", " "))
    out = []
    for w in words:
        if w in _STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return list(dict.fromkeys(out))


class AccessDenied(PermissionError):
    pass


class VesselAuthError(PermissionError):
    pass


@dataclass(frozen=True)
class VesselSession:
    vessel_id: str
    token: str
    expires_at: float


class ContinuityStore:
    """Open (or create) an owner's continuity store. Opening = unlocking."""

    def __init__(self, path: str | os.PathLike, passphrase: str, *, kdf: Optional[dict] = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA secure_delete=ON")
        self.conn.executescript(_SCHEMA)
        self._sessions: dict[str, VesselSession] = {}
        self._master = self._unlock(passphrase, kdf or _seal.DEFAULT_KDF)

    # ── lifecycle ────────────────────────────────────────────────────────
    def _meta(self, key: str) -> Optional[str]:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def _unlock(self, passphrase: str, kdf: dict) -> bytes:
        salt_hex = self._meta("kdf_salt")
        if salt_hex is None:
            salt = os.urandom(16)
            params = {k: int(kdf[k]) for k in ("n", "r", "p")}
            master = _seal.derive_master_key(passphrase, salt, **params)
            check = _seal.seal(master, b"bean-continuity-key-check", b"meta")
            with self.conn:
                self.conn.executemany("INSERT INTO meta(key,value) VALUES (?,?)", [
                    ("schema_version", str(SCHEMA_VERSION)),
                    ("store_id", str(uuid.uuid4())),
                    ("kdf_salt", salt.hex()),
                    ("kdf_params", json.dumps(params)),
                    ("key_check", check.hex()),
                    ("created_at", now_iso()),
                ])
            self._audit("store_created", "owner", self._meta("store_id"), {})
            return master
        params = json.loads(self._meta("kdf_params"))
        master = _seal.derive_master_key(passphrase, bytes.fromhex(salt_hex), **params)
        try:
            _seal.open_sealed(master, bytes.fromhex(self._meta("key_check")), b"meta")
        except _seal.SealError:
            self.conn.close()
            raise PermissionError("wrong passphrase for this continuity store") from None
        version = int(self._meta("schema_version"))
        if version > SCHEMA_VERSION:
            self.conn.close()
            raise RuntimeError(f"store schema {version} is newer than this code ({SCHEMA_VERSION})")
        return master

    @property
    def store_id(self) -> str:
        return self._meta("store_id")

    def close(self):
        self._master = b""
        self._sessions.clear()
        self.conn.close()

    # ── audit (content-free, hash-chained) ───────────────────────────────
    def _audit(self, action: str, actor: str, target: str, detail: dict):
        row = self.conn.execute("SELECT entry_hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row["entry_hash"] if row else "0" * 64
        at = now_iso()
        body = json.dumps([at, action, actor, target, detail, prev], sort_keys=True)
        entry = hashlib.sha256(body.encode()).hexdigest()
        with self.conn:
            self.conn.execute(
                "INSERT INTO audit(at,action,actor,target,detail,prev_hash,entry_hash) "
                "VALUES (?,?,?,?,?,?,?)",
                (at, action, actor, target, json.dumps(detail, sort_keys=True), prev, entry))

    def verify_audit(self) -> dict:
        prev = "0" * 64
        count = 0
        for row in self.conn.execute("SELECT * FROM audit ORDER BY seq"):
            body = json.dumps([row["at"], row["action"], row["actor"], row["target"],
                               json.loads(row["detail"]), prev], sort_keys=True)
            if row["prev_hash"] != prev or hashlib.sha256(body.encode()).hexdigest() != row["entry_hash"]:
                return {"ok": False, "broken_at_seq": row["seq"], "entries_checked": count}
            prev = row["entry_hash"]
            count += 1
        return {"ok": True, "entries_checked": count, "head": prev}

    def audit_entries(self, action: Optional[str] = None) -> list[dict]:
        sql, args = "SELECT * FROM audit", ()
        if action:
            sql, args = sql + " WHERE action=?", (action,)
        return [dict(r) for r in self.conn.execute(sql + " ORDER BY seq", args)]

    def metric(self, kind: str, detail: dict):
        with self.conn:
            self.conn.execute("INSERT INTO metrics(at,kind,detail) VALUES (?,?,?)",
                              (now_iso(), kind, json.dumps(detail, sort_keys=True)))

    def metric_counts(self) -> dict[str, int]:
        return {r["kind"]: r["n"] for r in self.conn.execute(
            "SELECT kind, COUNT(*) AS n FROM metrics GROUP BY kind")}

    # ── blinding helpers ─────────────────────────────────────────────────
    def blind(self, label: str, value: str) -> str:
        return _seal.blind(self._master, label, value)

    # ── interaction vessels ──────────────────────────────────────────────
    def register_vessel(self, label: str, kind: str) -> tuple[str, bytes]:
        """Owner registers a device/interface. Returns (vessel_id, secret).

        The secret is shown once; the vessel keeps it. The store keeps a sealed
        copy so it can verify challenge responses after restarts and restores.
        """
        vessel_id = "vsl_" + uuid.uuid4().hex[:16]
        secret = os.urandom(32)
        with self.conn:
            self.conn.execute(
                "INSERT INTO vessels(vessel_id,label,kind,secret_sealed,registered_at) VALUES (?,?,?,?,?)",
                (vessel_id, label[:80], kind[:40],
                 _seal.seal(self._master, secret, vessel_id.encode()), now_iso()))
        self._audit("vessel_registered", "owner", vessel_id, {"kind": kind[:40]})
        return vessel_id, secret

    def revoke_vessel(self, vessel_id: str):
        with self.conn:
            cur = self.conn.execute("UPDATE vessels SET revoked_at=? WHERE vessel_id=? AND revoked_at IS NULL",
                                    (now_iso(), vessel_id))
        for token, s in list(self._sessions.items()):
            if s.vessel_id == vessel_id:
                del self._sessions[token]
        if cur.rowcount:
            self._audit("vessel_revoked", "owner", vessel_id, {})

    def issue_challenge(self, vessel_id: str) -> str:
        row = self.conn.execute("SELECT revoked_at FROM vessels WHERE vessel_id=?", (vessel_id,)).fetchone()
        if row is None or row["revoked_at"]:
            self._audit("vessel_challenge_refused", "unknown", vessel_id, {})
            raise VesselAuthError("unknown or revoked vessel")
        challenge = os.urandom(24).hex()
        with self.conn:
            self.conn.execute("INSERT INTO challenges(challenge,vessel_id,issued_at) VALUES (?,?,?)",
                              (challenge, vessel_id, time.time()))
        return challenge

    @staticmethod
    def answer_challenge(secret: bytes, vessel_id: str, challenge: str) -> str:
        """What the vessel computes with its secret. Pure; no store access."""
        return hmac.new(secret, f"{vessel_id}:{challenge}".encode(), hashlib.sha256).hexdigest()

    def authenticate(self, vessel_id: str, challenge: str, response: str) -> VesselSession:
        row = self.conn.execute(
            "SELECT c.issued_at, c.used, v.secret_sealed, v.revoked_at FROM challenges c "
            "JOIN vessels v ON v.vessel_id=c.vessel_id WHERE c.challenge=? AND c.vessel_id=?",
            (challenge, vessel_id)).fetchone()
        with self.conn:
            self.conn.execute("UPDATE challenges SET used=1 WHERE challenge=?", (challenge,))
        ok = (row is not None and not row["used"] and not row["revoked_at"]
              and time.time() - row["issued_at"] <= CHALLENGE_SECONDS)
        if ok:
            secret = _seal.open_sealed(self._master, row["secret_sealed"], vessel_id.encode())
            ok = hmac.compare_digest(self.answer_challenge(secret, vessel_id, challenge), str(response))
        if not ok:
            self._audit("vessel_auth_failed", "unknown", vessel_id, {})
            raise VesselAuthError("vessel authentication failed")
        session = VesselSession(vessel_id, os.urandom(16).hex(), time.time() + SESSION_SECONDS)
        self._sessions[session.token] = session
        self._audit("vessel_authenticated", vessel_id, vessel_id, {})
        return session

    def check_session(self, session: VesselSession) -> str:
        live = self._sessions.get(getattr(session, "token", None))
        if live is None or live != session or live.expires_at < time.time():
            raise VesselAuthError("no valid vessel session")
        return live.vessel_id

    # ── consent and app grants ───────────────────────────────────────────
    def set_consent(self, domain: Domain | str, granted: bool, *, purge: bool = False) -> int:
        domain = Domain(domain)
        with self.conn:
            self.conn.execute("INSERT INTO consents(domain,granted,updated_at) VALUES (?,?,?) "
                              "ON CONFLICT(domain) DO UPDATE SET granted=excluded.granted, "
                              "updated_at=excluded.updated_at", (domain.value, int(granted), now_iso()))
        self._audit("consent_set", "owner", domain.value, {"granted": granted, "purge": purge})
        purged = 0
        if not granted and purge:
            for row in self.conn.execute("SELECT record_id FROM records WHERE domain=? AND status!='deleted'",
                                         (domain.value,)).fetchall():
                self.delete_record(row["record_id"], reason="consent_revoked_purge")
                purged += 1
        return purged

    def domain_allowed(self, domain: Domain | str) -> bool:
        domain = Domain(domain)
        if domain not in CONSENT_REQUIRED:
            row = self.conn.execute("SELECT granted FROM consents WHERE domain=?", (domain.value,)).fetchone()
            return row is None or bool(row["granted"])
        row = self.conn.execute("SELECT granted FROM consents WHERE domain=?", (domain.value,)).fetchone()
        return bool(row and row["granted"])

    def grant(self, principal: str, domain: Domain | str, purpose: str, *, expires_at: Optional[str] = None) -> str:
        domain = Domain(domain)
        if principal == "owner":
            raise ValueError("'owner' is reserved")
        if not purpose or len(purpose) > 200:
            raise ValueError("a specific purpose is required")
        grant_id = "grt_" + uuid.uuid4().hex[:16]
        with self.conn:
            self.conn.execute("INSERT INTO grants(grant_id,principal,domain,purpose,created_at,expires_at) "
                              "VALUES (?,?,?,?,?,?)", (grant_id, principal, domain.value, purpose, now_iso(), expires_at))
        self._audit("grant_created", "owner", grant_id,
                    {"principal": principal, "domain": domain.value, "purpose": purpose})
        return grant_id

    def revoke_grant(self, grant_id: str):
        with self.conn:
            self.conn.execute("UPDATE grants SET revoked_at=? WHERE grant_id=?", (now_iso(), grant_id))
        self._audit("grant_revoked", "owner", grant_id, {})

    def readable_domains(self, principal: str, purpose: Optional[str]) -> set[str]:
        """Domains this principal may read for this purpose, after consent."""
        if principal == "owner":
            allowed = {d.value for d in Domain}
        else:
            stamp = now_iso()
            rows = self.conn.execute(
                "SELECT domain FROM grants WHERE principal=? AND purpose=? AND revoked_at IS NULL "
                "AND (expires_at IS NULL OR expires_at > ?)", (principal, purpose or "", stamp))
            allowed = {r["domain"] for r in rows}
        return {d for d in allowed if self.domain_allowed(d)}

    # ── records (used by consolidation) ──────────────────────────────────
    def _record_key(self, record_id: str) -> Optional[bytes]:
        row = self.conn.execute("SELECT wrapped FROM record_keys WHERE record_id=?", (record_id,)).fetchone()
        if row is None:
            return None
        return _seal.open_sealed(self._master, row["wrapped"], record_id.encode())

    def _insert_record(self, *, subject: str, value_norm: str, domain: str, kind: str,
                       status: str, verification: str, confidence: float, payload: dict,
                       valid_from: Optional[str], correction_of: Optional[str] = None) -> str:
        record_id = "mem_" + uuid.uuid4().hex
        key = os.urandom(32)
        stamp = now_iso()
        sealed = _seal.seal(key, json.dumps(payload, sort_keys=True).encode(), record_id.encode())
        with self.conn:
            self.conn.execute(
                "INSERT INTO records(record_id,subject_blind,value_blind,domain,kind,status,verification,"
                "confidence,created_at,updated_at,valid_from,correction_of,payload_sealed) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record_id, self.blind("subject", subject), self.blind("value", subject + "\x1f" + value_norm),
                 domain, kind, status, verification, confidence, stamp, stamp, valid_from, correction_of, sealed))
            self.conn.execute("INSERT INTO record_keys(record_id,wrapped) VALUES (?,?)",
                              (record_id, _seal.seal(self._master, key, record_id.encode())))
            self.conn.executemany(
                "INSERT OR IGNORE INTO token_index(token,record_id) VALUES (?,?)",
                [(self.blind("tok", t), record_id)
                 for t in tokens(subject + " " + payload.get("value", "") + " " + payload.get("reasoning", ""))])
        return record_id

    def _update_payload(self, record_id: str, payload: dict):
        key = self._record_key(record_id)
        sealed = _seal.seal(key, json.dumps(payload, sort_keys=True).encode(), record_id.encode())
        with self.conn:
            self.conn.execute("UPDATE records SET payload_sealed=?, updated_at=? WHERE record_id=?",
                              (sealed, now_iso(), record_id))

    def read_record(self, record_id: str) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM records WHERE record_id=?", (record_id,)).fetchone()
        if row is None:
            return None
        out = {k: row[k] for k in ("record_id", "domain", "kind", "status", "verification", "confidence",
                                   "created_at", "updated_at", "valid_from", "superseded_by", "correction_of")}
        key = self._record_key(record_id)
        if key is None or row["payload_sealed"] is None:
            out["content_available"] = False
            return out
        out.update(json.loads(_seal.open_sealed(key, row["payload_sealed"], record_id.encode())))
        out["content_available"] = True
        out["independent_sources"] = self.conn.execute(
            "SELECT COUNT(*) FROM assertions WHERE record_id=?", (record_id,)).fetchone()[0]
        out["total_assertions"] = self.conn.execute(
            "SELECT COALESCE(SUM(repeat_count),0) FROM assertions WHERE record_id=?", (record_id,)).fetchone()[0]
        return out

    def records_for_subject(self, subject: str, statuses: Iterable[str] = ("active", "contested")) -> list[dict]:
        statuses = tuple(statuses)
        marks = ",".join("?" * len(statuses))
        rows = self.conn.execute(
            f"SELECT record_id FROM records WHERE subject_blind=? AND status IN ({marks}) ORDER BY created_at",
            (self.blind("subject", subject.strip().casefold()), *statuses)).fetchall()
        return [self.read_record(r["record_id"]) for r in rows]

    def candidate_record_ids(self, query_tokens: Iterable[str]) -> dict[str, int]:
        """record_id -> number of matching query tokens (blind-index lookup)."""
        hits: dict[str, int] = {}
        for t in query_tokens:
            for r in self.conn.execute("SELECT record_id FROM token_index WHERE token=?", (self.blind("tok", t),)):
                hits[r["record_id"]] = hits.get(r["record_id"], 0) + 1
        return hits

    def delete_record(self, record_id: str, *, reason: str = "owner_request") -> bool:
        """Crypto-shred: destroy the key, drop ciphertext and index entries, keep a tombstone."""
        row = self.conn.execute("SELECT status FROM records WHERE record_id=?", (record_id,)).fetchone()
        if row is None or row["status"] == "deleted":
            return False
        stamp = now_iso()
        with self.conn:
            self.conn.execute("DELETE FROM record_keys WHERE record_id=?", (record_id,))
            self.conn.execute("DELETE FROM token_index WHERE record_id=?", (record_id,))
            self.conn.execute("DELETE FROM assertions WHERE record_id=?", (record_id,))
            self.conn.execute("UPDATE records SET status='deleted', payload_sealed=NULL, value_blind='', "
                              "updated_at=? WHERE record_id=?", (stamp, record_id))
            self.conn.execute("INSERT OR IGNORE INTO tombstones(record_id,deleted_at) VALUES (?,?)",
                              (record_id, stamp))
        self._audit("record_deleted", "owner", record_id, {"reason": reason})
        return True

    def checkpoint(self):
        """Flush WAL so deleted pages are overwritten in the main file too."""
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
