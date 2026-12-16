"""Portable export, verified restore, and deletion replay.

The export is a single JSON document (``bean-continuity-export/1``). Record
content stays sealed inside it; restoring needs the owner passphrase. It
depends on no model, provider, or BEAN runtime — any future implementation
that reads this format and the seal envelope can recover the memories.

Backups made before a deletion still hold that record's wrapped key. To keep
legitimate deletion effective, ``restore`` replays tombstones: from the export
itself and from any newer deletion ledger the owner supplies.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable

from .store import ContinuityStore, now_iso

FORMAT = "bean-continuity-export/1"
_TABLES = ("meta", "vessels", "consents", "grants", "candidates", "records", "record_keys",
           "assertions", "token_index", "corrected_values", "tombstones", "metrics", "audit")
_BLOBS = {"secret_sealed", "payload_sealed", "wrapped"}


class RestoreError(Exception):
    pass


def _rows(conn, table: str) -> list[dict]:
    out = []
    for r in conn.execute(f"SELECT * FROM {table}"):
        d = dict(r)
        for k in _BLOBS & d.keys():
            if d[k] is not None:
                d[k] = bytes(d[k]).hex()
        out.append(d)
    return out


def _digest(tables: dict) -> str:
    return hashlib.sha256(json.dumps(tables, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def export_store(store: ContinuityStore, path: str | Path) -> dict:
    audit = store.verify_audit()
    if not audit["ok"]:
        raise RestoreError(f"refusing to export a store with a broken audit chain at {audit['broken_at_seq']}")
    tables = {t: _rows(store.conn, t) for t in _TABLES}
    doc = {"format": FORMAT, "store_id": store.store_id, "exported_at": now_iso(),
           "tables": tables, "manifest_sha256": _digest(tables)}
    Path(path).write_text(json.dumps(doc, sort_keys=True))
    store._audit("store_exported", "owner", store.store_id, {"manifest_sha256": doc["manifest_sha256"]})
    return {"path": str(path), "manifest_sha256": doc["manifest_sha256"],
            "records": len(tables["records"]), "tombstones": len(tables["tombstones"])}


def deletion_ledger(store: ContinuityStore) -> list[str]:
    """Record ids that must stay deleted on any restore. Contains no content."""
    return [r["record_id"] for r in store.conn.execute("SELECT record_id FROM tombstones ORDER BY deleted_at")]


def restore(export_path: str | Path, target_path: str | Path, passphrase: str, *,
            replay_tombstones: Iterable[str] = ()) -> ContinuityStore:
    doc = json.loads(Path(export_path).read_text())
    if doc.get("format") != FORMAT:
        raise RestoreError("unknown export format")
    tables = doc["tables"]
    if _digest(tables) != doc.get("manifest_sha256"):
        raise RestoreError("export manifest mismatch (file altered or truncated)")
    target = Path(target_path)
    if target.exists():
        raise RestoreError("restore target already exists; restore into a new path")
    import sqlite3
    from .store import _SCHEMA
    conn = sqlite3.connect(str(target))
    conn.executescript(_SCHEMA)
    with conn:
        for table in _TABLES:
            for row in tables[table]:
                vals = {k: (bytes.fromhex(v) if k in _BLOBS and v is not None else v) for k, v in row.items()}
                cols = ",".join(vals)
                conn.execute(f"INSERT INTO {table}({cols}) VALUES ({','.join('?' * len(vals))})",
                             tuple(vals.values()))
    conn.close()
    store = ContinuityStore(target, passphrase)  # raises on wrong passphrase
    audit = store.verify_audit()
    if not audit["ok"]:
        store.close()
        raise RestoreError(f"audit chain broken at seq {audit['broken_at_seq']}")
    replayed = 0
    for rid in set(replay_tombstones) | {r["record_id"] for r in tables["tombstones"]}:
        if store.delete_record(rid, reason="tombstone_replay_on_restore"):
            replayed += 1
    store._audit("store_restored", "owner", store.store_id,
                 {"from_manifest": doc["manifest_sha256"], "tombstones_replayed": replayed})
    return store
