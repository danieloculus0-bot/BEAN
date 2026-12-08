#!/usr/bin/env python3
"""Repeat genuine Core drawing practice using an isolated ART-only journal.

The automated export review checks a bounded generic input scope and exact
artifact bytes. It is not human review, artistic evaluation, or evidence of
learning. No journal/database is exported. Failed original runs stay intact.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bean.creativity.artifacts import file_hash, utc_now, write_json, OllamaVisionReviewer
from bean.creativity.sketch_lab import SketchLab, configured_provider
from bean.learning import NativeReasoningService
from bean.learning.experimental import SCHEMA
from bean.optimization.autodev import canonical
from scripts.build_bean_draw_gallery import curate, validate_index, validate_svg, _validate_png

EXPERIMENT = "bean_draw_practice_v1"
TASK_PREFIX = "bean-draw-practice-v1-"
SUBJECTS = {
    "dragon": "A whimsical flying dragon",
    "sunflower": "A vibrant sunflower field in a gentle breeze",
    "mountains": "A magnificent snow-covered mountain range",
}
LEGACY_TASKS = {"contabo-pilot-20261124", "contabo-recognition-repair-20261124"}
LEGACY_SUBJECT = "A Sunset Over a Quiet Beach"
PRACTICE_STATES = {"started", "completed", "failed", "published", "publication_failed"}
TASK_PATTERN = re.compile(re.escape(TASK_PREFIX) + r"[a-f0-9]{32}\Z")
REQUIRED_OUTPUTS = {"run.json", "progress.json", "model_calls.json"} | {
    "attempt_%02d%s" % (attempt, suffix) for attempt in (1, 2) for suffix in (".json", ".raw.json")}
PUBLIC_OUTPUTS = REQUIRED_OUTPUTS | {
    "attempt_%02d%s" % (attempt, suffix) for attempt in (1, 2) for suffix in (".svg", ".png", ".vision.json")}
SQLITE_HEADER = b"SQLite format 3\0"
DATABASE_FILENAME = re.compile(
    r"(?:^|[._-])(?:sqlite\d*|db)(?:$|[._-])|[.-](?:wal|shm|journal)(?:\.gz)?$", re.I)


def art_only_events(db: Path) -> list[dict]:
    """Verify an existing journal read-only before any model or export access.

    A primary Core database, extra SQL objects, or any non-art journal event is
    rejected, even if it also happens to contain permitted drawing records.
    """
    db = Path(db)
    if db.is_symlink():
        raise ValueError("ART journal must not be a symlink")
    if not db.exists():
        return []
    connection = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        objects = connection.execute(
            "SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_autoindex_%'").fetchall()
        if {(row["type"], row["name"]) for row in objects} != {
                ("table", "attempts"), ("table", "sqlite_sequence")}:
            raise ValueError("An isolated ART-only Core journal is required")
        if [row[1] for row in connection.execute("PRAGMA table_info(attempts)")] != [
                "id", "objective", "iteration", "previous_digest", "payload", "entry_digest"]:
            raise ValueError("Unexpected ART journal schema")
        previous, events, completed = "GENESIS", [], set()
        for row in connection.execute("SELECT * FROM attempts ORDER BY id"):
            event = json.loads(row["payload"])
            if not isinstance(event, dict):
                raise ValueError("Invalid ART journal event")
            expected = hashlib.sha256(canonical({"previous": previous, "payload": event})).hexdigest()
            if (row["previous_digest"] != previous or row["entry_digest"] != expected
                    or event.get("objective") != row["objective"]
                    or event.get("iteration") != row["iteration"]):
                raise ValueError("Altered or discontinuous ART history")
            previous = expected
            data = event.get("data")
            if (event.get("schema") != SCHEMA or event.get("kind") != "trial"
                    or event.get("objective") != "lab026" or not isinstance(data, dict)
                    or data.get("schema") != SCHEMA or data.get("domain") != "sketch"):
                raise ValueError("Non-art event in practice journal")
            task, experiment = data.get("task_ref"), data.get("experiment")
            own = isinstance(task, str) and TASK_PATTERN.fullmatch(task) is not None
            if own:
                if (data.get("subject") not in SUBJECTS.values()
                        or data.get("subject_source") != "human"):
                    raise ValueError("Practice must use owner-selected generic subjects")
                if experiment == EXPERIMENT:
                    if data.get("state") not in PRACTICE_STATES:
                        raise ValueError("Unknown practice lifecycle event")
                    if data["state"] == "completed":
                        if task in completed:
                            raise ValueError("Duplicate practice completion")
                        completed.add(task)
                elif experiment not in {"bean_sketch_v1", "bean_sketch_run_v1"}:
                    raise ValueError("Unknown practice experiment")
                if (data.get("reference_urls", []) or data.get("research_status", "not_requested") != "not_requested"):
                    raise ValueError("Practice cannot include online research")
            elif (task not in LEGACY_TASKS or data.get("subject") != LEGACY_SUBJECT
                  or experiment not in {"bean_sketch_v1", "bean_sketch_run_v1"}):
                raise ValueError("Unapproved history in ART-only journal")
            events.append(event)
        return events
    finally:
        connection.close()


def choose_subject(events: list[dict], requested: str | None = None) -> str:
    if requested is not None:
        if requested in SUBJECTS:
            return SUBJECTS[requested]
        if requested in SUBJECTS.values():
            return requested
        raise ValueError("Subject must be dragon, sunflower, or mountains")
    completed = [event["data"] for event in events
                 if event["data"].get("experiment") == EXPERIMENT
                 and event["data"].get("state") == "completed"]
    if not completed:
        return SUBJECTS["dragon"]
    titles = list(SUBJECTS.values())
    return titles[(titles.index(completed[-1]["subject"]) + 1) % len(titles)]


@contextmanager
def practice_lock(db: Path):
    """The existing journal is single-writer; release the lock on process exit."""
    import errno
    path = db.with_name(db.name + ".practice.lock")
    if path.is_symlink():
        raise ValueError("Practice lock must not be a symlink")
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            if os.name == "nt":
                # Match Core's audit-mirror byte-lock convention, but fail
                # immediately when another practice process owns the journal.
                import msvcrt
                if os.fstat(descriptor).st_size == 0:
                    os.write(descriptor, b"1")
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise ValueError("Another practice process owns this ART journal") from exc
        yield
    finally:
        os.close(descriptor)


def _safe_paths(db: Path, out_root: Path, site: Path) -> None:
    for path in (db, out_root, site):
        if any(part.is_symlink() for part in (path, *path.parents)):
            raise ValueError("Practice paths must not traverse symlinks")
    for outer, inner in ((out_root, db), (site, db), (site, out_root), (out_root, site)):
        if inner == outer or outer in inner.parents:
            raise ValueError("Journal, original archive, and gallery must be separate")
    _check_public_gallery(site)


def _check_public_gallery(site: Path) -> None:
    """Reject database payloads already present in a copied public gallery.

    Inspect only file headers, including at most 16 decompressed gzip bytes.
    A safe new source does not make an older destination safe to republish.
    """
    if any(part.is_symlink() for part in (site, *site.parents)):
        raise ValueError("Gallery contains symlinks")
    if not site.exists():
        return
    if not site.is_dir():
        raise ValueError("Gallery must be a directory")
    paths = list(site.rglob("*"))
    # Check the whole tree before opening any headers, including directory links.
    if any(path.is_symlink() for path in paths):
        raise ValueError("Gallery contains symlinks")
    for path in paths:
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("Gallery must contain regular files only")
        if DATABASE_FILENAME.search(path.name):
            raise ValueError("Database files cannot be included in a public drawing gallery")
        with path.open("rb") as stream:
            header = stream.read(len(SQLITE_HEADER))
            if header.startswith(b"\x1f\x8b"):
                stream.seek(0)
                try:
                    with gzip.GzipFile(fileobj=stream) as compressed:
                        header = b""
                        while len(header) < len(SQLITE_HEADER):
                            chunk = compressed.read1(len(SQLITE_HEADER) - len(header))
                            if not chunk:
                                break
                            header += chunk
                except (OSError, EOFError, zlib.error) as exc:
                    raise ValueError("Uninspectable gzip file in public drawing gallery") from exc
            if header == SQLITE_HEADER:
                raise ValueError("SQLite payload cannot be included in a public drawing gallery")


def _check_public_text(value) -> None:
    """Reject common secret/contact/network material without a private wordlist.

    This is a bounded automated scope check, not a general confidentiality
    classifier. Source isolation and the owner's release policy still apply.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            _check_public_text(key)
            _check_public_text(item)
    elif isinstance(value, list):
        for item in value:
            _check_public_text(item)
    elif isinstance(value, str):
        if re.search(r"https?://|ssh://|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
                     r"(?:\d{1,3}\.){3}\d{1,3}|-----BEGIN|"
                     r"(?:password|api[_ -]?key|access[_ -]?token|secret)\s*[:=]", value, re.I):
            raise ValueError("Export text is outside generic drawing scope")
        if value.startswith(("/", "~", "\\")) or re.match(r"[A-Za-z]:[\\/]", value):
            raise ValueError("Local absolute paths cannot be exported")
        if re.search(r'''(?:[\s"'=:(])(?:/(?:home|workspace|tmp|root|etc|Users)/|[A-Za-z]:[\\/])''', value):
            raise ValueError("Embedded local paths cannot be exported")


def automated_scope_review(source: Path) -> Path:
    """Bind the actual exported bytes to explicit, nonhuman scope checks."""
    source = Path(source)
    paths = list(source.iterdir())
    if source.is_symlink() or any(path.is_symlink() or not path.is_file() for path in paths):
        raise ValueError("Practice source must contain regular output files only")
    names = {path.name for path in paths}
    if not REQUIRED_OUTPUTS <= names or names - PUBLIC_OUTPUTS - {"practice.json", "public-review.json"}:
        raise ValueError("Unexpected or missing SketchLab output file")
    files = {}
    for path in paths:
        if path.name not in PUBLIC_OUTPUTS:
            continue
        raw = path.read_bytes()
        if path.suffix == ".json":
            _check_public_text(json.loads(raw))
        elif path.suffix == ".svg":
            validate_svg(raw)
        else:
            _validate_png(raw)
        files[path.name] = hashlib.sha256(raw).hexdigest()
    run = json.loads((source / "run.json").read_bytes())
    if (run.get("schema") != "bean.draw.run.v1" or run.get("execution_mode") != "live_model"
            or run.get("subject") not in SUBJECTS.values() or run.get("subject_source") != "human"
            or run.get("memory_mode") != "adaptive" or run.get("memory_scope") != "same_normalized_subject"
            or run.get("attempts") != 2 or not TASK_PATTERN.fullmatch(run.get("task_ref", ""))):
        raise ValueError("Only two-attempt genuine generic practice runs can be exported")
    _check_public_text(run)
    if run.get("model_calls_sha256") != files["model_calls.json"]:
        raise ValueError("Run does not bind the original model calls")
    artifacts = 0
    for attempt in (1, 2):
        sidecar = source / ("attempt_%02d.json" % attempt)
        row = json.loads(sidecar.read_bytes())
        if (row.get("subject") != run["subject"] or row.get("task_ref") != run["task_ref"]
                or row.get("run_id") != run["run_id"] or row.get("attempt") != attempt
                or row.get("execution_mode") != "live_model"
                or row.get("provider_kind") == "synthetic_fixture"
                or row.get("reference_urls") or row.get("research_status") != "not_requested"):
            raise ValueError("Drawing receipt is outside isolated generic practice scope")
        _check_public_text(row)
        raw_name = "attempt_%02d.raw.json" % attempt
        if row.get("raw_file") != raw_name or row.get("raw_sha256") != files[raw_name]:
            raise ValueError("Attempt does not bind its original raw replies")
        external = row.get("external_feedback") or {}
        if external.get("review_file") is not None:
            vision_name = "attempt_%02d.vision.json" % attempt
            if external.get("review_file") != vision_name or external.get("review_sha256") != files.get(vision_name):
                raise ValueError("Attempt does not bind its original vision review")
        if row.get("svg_file") is None:
            continue  # Failed sidecars and raw replies are included in the reviewed archive.
        if row.get("verification_state") != "artifacts_verified":
            raise ValueError("Practice export needs a verified SVG and PNG")
        svg_name, png_name = "attempt_%02d.svg" % attempt, "attempt_%02d.png" % attempt
        if row.get("svg_file") != svg_name or row.get("png_file") != png_name:
            raise ValueError("Unexpected drawing filename")
        validate_svg((source / svg_name).read_bytes())
        for name in (sidecar.name, svg_name, png_name):
            if (source / name).is_symlink():
                raise ValueError("Symlinked public artifact")
            files[name] = file_hash(source / name)
        artifacts += 1
    if not artifacts:
        raise ValueError("Zero valid practice drawings; retaining last good gallery")
    report = {
        "schema": "bean.draw.public-review.v1", "public_safe": True,
        "reviewer": "BEAN automated generic drawing scope checker v2 (not human)",
        "reviewed_at_utc": utc_now(), "files": files,
        "checker_source_sha256": file_hash(Path(__file__)),
        "review_method": "isolated ART journal, fixed generic owner subjects, no online research, all original SketchLab outputs screened and SHA-256 bound, raw/vision links checked, SVG/PNG security; curator verifies previews and run binding",
        "human_review": False, "artistic_quality_evaluated": False,
        "learning_improvement_verified": False,
        "limitations": "Automated scope review is not human confidentiality review or authenticated visual ground truth. No quality or learning guarantee.",
    }
    destination = source / "public-review.json"
    if destination.exists():
        previous = json.loads(destination.read_bytes())
        _check_public_text(previous)
        if previous.get("files") != files or previous.get("reviewer") != report["reviewer"]:
            raise ValueError("Refusing to replace an earlier public scope review")
        return destination
    write_json(destination, report)
    return destination


def _archive_reviewed_run(source: Path, stage: Path, review: Path) -> str:
    """Copy every reviewed original unchanged; existing archives are immutable."""
    report = json.loads(review.read_bytes())
    task = json.loads((source / "run.json").read_bytes())["task_ref"]
    relative = "runs/practice/" + task
    destination = stage / relative
    expected = set(report["files"]) | {"public-review.json"}
    if not set(report["files"]) <= PUBLIC_OUTPUTS or not REQUIRED_OUTPUTS <= set(report["files"]):
        raise ValueError("Invalid public archive inventory")
    if destination.exists() and {path.name for path in destination.iterdir()} != expected:
        raise ValueError("Conflicting immutable public run archive")
    destination.mkdir(parents=True, exist_ok=True)
    for name in sorted(expected):
        original = source / name
        raw = original.read_bytes()
        if name != "public-review.json" and hashlib.sha256(raw).hexdigest() != report["files"][name]:
            raise ValueError("Original changed after exact-byte scope review")
        target = destination / name
        if target.exists():
            if target.is_symlink() or not target.is_file() or target.read_bytes() != raw:
                raise ValueError("Conflicting immutable public run bytes")
        else:
            target.write_bytes(raw)
        if target.read_bytes() != raw:
            raise ValueError("Public run archive readback failed")
    return relative


def publish_run(source: Path, site: Path, *, asset_ref="main", asset_base=None) -> dict:
    """Curate a complete sibling copy; roll back if its final rename fails."""
    source, site = Path(source), Path(site)
    _check_public_gallery(site)
    review = automated_scope_review(source)
    site.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="." + site.name + ".practice-stage-", dir=site.parent))
    backup = site.with_name("." + site.name + ".practice-last-good-" + uuid.uuid4().hex)
    moved = False
    try:
        if site.exists():
            shutil.copytree(site, stage, dirs_exist_ok=True, symlinks=True)
            _check_public_gallery(stage)
        else:
            stage.joinpath("index.html").write_bytes(ROOT.joinpath("docs/bean-draw/index.html").read_bytes())
        result = curate(source, stage, review=review, asset_ref=asset_ref, asset_base=asset_base)
        public_run = _archive_reviewed_run(source, stage, review)
        listing = json.loads((stage / "index.json").read_bytes())
        validate_index(stage, listing)
        _check_public_gallery(stage)
        if not any(entry.get("origin") == "live_model_artifact_verified" for entry in listing["entries"]):
            raise ValueError("No verified artwork in staged gallery")
        if site.exists():
            site.rename(backup)
            moved = True
        try:
            stage.rename(site)
        except BaseException:
            if moved:
                backup.rename(site)
                moved = False
            raise
        if moved:
            # Cleanup cannot turn an already successful checked swap into a
            # failed publication. A leftover backup remains a rollback copy.
            shutil.rmtree(backup, ignore_errors=True)
        return {**result, "index": str(site / "index.json"), "public_run": public_run}
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def run_practice(*, db: Path, out_root: Path, site: Path, subject=None,
                 vision_model="gemma3:4b", backend="stdlib", asset_ref="main", asset_base=None) -> dict:
    # Check lexical paths before resolve() can hide a symlink.
    db, out_root, site = (Path(path).absolute() for path in (db, out_root, site))
    _safe_paths(db, out_root, site)
    db, out_root, site = (path.resolve() for path in (db, out_root, site))
    _safe_paths(db, out_root, site)
    art_only_events(db)  # No provider or export side effect may precede this gate.
    db.parent.mkdir(parents=True, exist_ok=True)
    with practice_lock(db):
        events = art_only_events(db)
        title = choose_subject(events, subject)
        task = TASK_PREFIX + uuid.uuid4().hex
        out_root.mkdir(parents=True, exist_ok=True)
        source = out_root / task
        source.mkdir()
        core = NativeReasoningService(db)
        base = {"schema": SCHEMA, "experiment": EXPERIMENT, "domain": "sketch",
                "task_ref": task, "subject": title, "subject_source": "human"}
        def record(state):
            return core.bank.record_trial({**base, "state": state, "created_at_utc": utc_now()})
        operational = {"schema": "bean.draw.practice.v1", "task_ref": task,
                       "subject": title, "subject_source": "human", "human_review": False,
                       "wrapper_source_sha256": file_hash(Path(__file__)),
                       "weights_updated": False, "learning_improvement_verified": False}
        record("started")
        try:
            try:
                model = configured_provider()
                core.model = model
                judge = OllamaVisionReviewer(vision_model)
                # Relative generic paths keep machine/user directory names out
                # of the immutable run receipt exported by the existing curator.
                previous_cwd = Path.cwd()
                try:
                    os.chdir(out_root)
                    result = SketchLab(core, visual_judge=judge).run(
                        task_ref=task, output_dir=Path(task), subject=title,
                        allow_online=False, require_live=True, max_attempts=2,
                        complete_all_attempts=True, memory_mode="adaptive",
                        subject_memory_only=True, backend=backend)
                finally:
                    os.chdir(previous_cwd)
                if result["attempts"] != 2:
                    raise ValueError("Practice did not retain both requested attempts")
                operational.update(state="completed", attempts=result["attempts"],
                                   final_status=result["final_status"])
                record("completed")
            except (OSError, ValueError, RuntimeError, ImportError) as exc:
                record("failed")
                operational.update(state="failed", error_type=type(exc).__name__)
                write_json(source / "practice.json", operational)
                raise
            try:
                published = publish_run(source, site, asset_ref=asset_ref, asset_base=asset_base)
                operational.update(state="published", gallery=published, public_run=published.get("public_run"))
                record("published")
            except (OSError, ValueError, RuntimeError, ImportError) as exc:
                record("publication_failed")
                operational.update(state="publication_failed", error_type=type(exc).__name__)
                write_json(source / "practice.json", operational)
                raise
            write_json(source / "practice.json", operational)
            return operational
        finally:
            core.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="Dedicated ART-only Core SQLite journal")
    parser.add_argument("--out-root", type=Path, required=True, help="Local immutable original run archive")
    parser.add_argument("--site", type=Path, required=True, help="Gallery checkout/staging path; publish separately")
    parser.add_argument("--subject", choices=tuple(SUBJECTS), help="Owner-selected subject; default rotates")
    parser.add_argument("--vision-model", default="gemma3:4b")
    parser.add_argument("--backend", choices=("auto", "drawsvg", "stdlib"), default="stdlib")
    parser.add_argument("--asset-ref", default="main")
    parser.add_argument("--asset-base")
    args = parser.parse_args()
    try:
        result = run_practice(**vars(args))
    except (OSError, ValueError, RuntimeError, ImportError, sqlite3.Error) as exc:
        print(json.dumps({"state": "failed", "error_type": type(exc).__name__,
                          "message": "Practice stopped; original evidence and last good gallery retained."}))
        raise SystemExit(2)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
