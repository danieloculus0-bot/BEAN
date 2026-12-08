"""Synthetic mechanism tests in temporary directories; no artwork publication.

Transport receipts below simulate live fields solely to exercise the existing
curator boundary. They are never evidence of live inference or artistic skill.
"""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from bean.creativity.sketch_lab import SketchLab, feedback_context, drawing_memory_context
from bean.learning import NativeReasoningService
from bean.learning.experimental import SCHEMA
from bean.tests.test_sketch_lab import FakeModel, drawing, review, plan
from bean.tests.test_bean_draw_gallery import reviewed_transport_case
from scripts import run_bean_draw_practice as practice


def lifecycle(subject=None, state="completed", task=None):
    return {"schema": SCHEMA, "experiment": practice.EXPERIMENT, "domain": "sketch",
            "task_ref": task or practice.TASK_PREFIX + "a" * 32,
            "subject": subject or practice.SUBJECTS["dragon"], "subject_source": "human", "state": state}


def append(db, data):
    core = NativeReasoningService(db)
    try:
        core.bank.record_trial(data)
    finally:
        core.close()


def snapshot(folder):
    return {str(path.relative_to(folder)): path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


@pytest.mark.parametrize("mutation", ["extra_table", "view", "trigger", "nonart", "unknown_task", "altered"])
def test_mixed_or_altered_journal_fails_before_provider_and_output(tmp_path, monkeypatch, mutation):
    db = tmp_path / "core.sqlite3"
    append(db, lifecycle())
    with sqlite3.connect(db) as connection:
        if mutation == "extra_table":
            connection.execute("CREATE TABLE private_core_state (content TEXT)")
        elif mutation == "view":
            connection.execute("CREATE VIEW unrelated AS SELECT payload FROM attempts")
        elif mutation == "trigger":
            connection.execute("CREATE TRIGGER unexpected AFTER INSERT ON attempts BEGIN SELECT 1; END")
        elif mutation == "altered":
            connection.execute("UPDATE attempts SET entry_digest=?", ("0" * 64,))
    if mutation == "nonart":
        append(db, {**lifecycle(task=practice.TASK_PREFIX + "b" * 32), "domain": "other"})
    elif mutation == "unknown_task":
        append(db, {**lifecycle(), "task_ref": "unrelated-art-task"})
    called = []
    monkeypatch.setattr(practice, "configured_provider", lambda: called.append(True))
    before = db.read_bytes()
    with pytest.raises(ValueError):
        practice.run_practice(db=db, out_root=tmp_path / "originals", site=tmp_path / "site")
    assert not called and db.read_bytes() == before
    assert not (tmp_path / "originals").exists() and not (tmp_path / "site").exists()


def test_narrow_legacy_art_exceptions_and_unknown_subject_rejected(tmp_path):
    db = tmp_path / "art.sqlite3"
    for task in practice.LEGACY_TASKS:
        append(db, {"schema": SCHEMA, "experiment": "bean_sketch_run_v1", "domain": "sketch",
                    "task_ref": task, "subject": practice.LEGACY_SUBJECT})
    assert len(practice.art_only_events(db)) == 2
    append(db, {**lifecycle(), "subject": "unapproved generic subject"})
    with pytest.raises(ValueError, match="owner-selected"):
        practice.art_only_events(db)


def test_rotation_survives_actual_process_restarts_and_counts_completion_once(tmp_path):
    db = tmp_path / "art.sqlite3"
    code = """
import json, sys
from pathlib import Path
from bean.learning import NativeReasoningService
from bean.learning.experimental import SCHEMA
from scripts.run_bean_draw_practice import art_only_events, choose_subject, EXPERIMENT, TASK_PREFIX
db = Path(sys.argv[1])
subject = choose_subject(art_only_events(db))
core = NativeReasoningService(db)
base = dict(schema=SCHEMA, experiment=EXPERIMENT, domain='sketch', task_ref=TASK_PREFIX+sys.argv[2]*32,
            subject=subject, subject_source='human')
try:
    core.bank.record_trial(dict(base, state='started'))
    core.bank.record_trial(dict(base, state='completed'))
    core.bank.record_trial(dict(base, state='published'))
finally:
    core.close()
print(json.dumps(subject))
"""
    seen = []
    for identity in "abcd":
        result = subprocess.run([sys.executable, "-c", code, str(db), identity],
                                cwd=practice.ROOT, check=True, capture_output=True, text=True, timeout=60)
        seen.append(json.loads(result.stdout))
    assert seen == list(practice.SUBJECTS.values()) + [practice.SUBJECTS["dragon"]]
    assert len(practice.art_only_events(db)) == 12
    append(db, lifecycle(task=practice.TASK_PREFIX + "d" * 32))
    with pytest.raises(ValueError, match="Duplicate"):
        practice.art_only_events(db)


def test_missing_provider_preserves_failure_and_last_good_without_completion(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("last good synthetic sentinel")
    before = snapshot(site)
    def absent():
        raise ValueError("Synthetic missing-provider condition")
    monkeypatch.setattr(practice, "configured_provider", absent)
    db, archive = tmp_path / "art.sqlite3", tmp_path / "originals"
    with pytest.raises(ValueError, match="missing-provider"):
        practice.run_practice(db=db, out_root=archive, site=site)
    assert snapshot(site) == before
    operational = json.loads(next(archive.glob("*/practice.json")).read_bytes())
    assert operational["state"] == "failed"
    events = practice.art_only_events(db)
    assert [event["data"]["state"] for event in events] == ["started", "failed"]
    assert practice.choose_subject(events) == practice.SUBJECTS["dragon"]


@pytest.mark.parametrize("filename", [
    "art.sqlite", "art.sqlite3.gz", "art.DB", "art.db-wal", "art.sqlite3-shm",
    "art.sqlite3-journal", "art.wal.gz", "art.shm", "art.journal",
])
def test_existing_database_filename_blocks_before_provider(tmp_path, monkeypatch, filename):
    site = tmp_path / "site"
    site.joinpath("runs").mkdir(parents=True)
    target = site / "runs" / filename
    target.write_bytes(b"Synthetic database-name fixture only")
    before = snapshot(site)
    called = []
    monkeypatch.setattr(practice, "configured_provider", lambda: called.append(True))
    with pytest.raises(ValueError, match="Database files"):
        practice.run_practice(db=tmp_path / "art.sqlite3", out_root=tmp_path / "originals", site=site)
    assert not called and not (tmp_path / "art.sqlite3").exists()
    assert not (tmp_path / "originals").exists() and snapshot(site) == before


@pytest.mark.parametrize("compressed", [False, True])
def test_misnamed_sqlite_payload_blocks_provider_and_manual_copy(tmp_path, monkeypatch, compressed):
    site = tmp_path / "site"
    site.mkdir()
    # A synthetic signature suffices; never copy a real journal into this test.
    payload = practice.SQLITE_HEADER + b"Synthetic non-database bytes" * 100
    (site / "apparently-art.png").write_bytes(gzip.compress(payload) if compressed else payload)
    before = snapshot(site)
    called = []
    monkeypatch.setattr(practice, "configured_provider", lambda: called.append(True))
    with pytest.raises(ValueError, match="SQLite payload"):
        practice.run_practice(db=tmp_path / "art.sqlite3", out_root=tmp_path / "originals", site=site)
    monkeypatch.setattr(practice, "automated_scope_review", lambda *_: pytest.fail("Source review preceded destination guard"))
    monkeypatch.setattr(practice.shutil, "copytree", lambda *a, **k: pytest.fail("Unsafe destination copied"))
    with pytest.raises(ValueError, match="SQLite payload"):
        practice.publish_run(tmp_path / "unused-source", site)
    assert not called and snapshot(site) == before
    assert not list(tmp_path.glob(".*.practice-stage-*"))


def test_destination_symlink_is_rejected_before_reading_headers(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    target = tmp_path / "synthetic-target.txt"
    target.write_text("Synthetic target, never to be opened")
    try:
        (site / "linked.txt").symlink_to(target)
    except OSError:
        pytest.skip("Creating symlinks unavailable on this platform")
    monkeypatch.setattr(Path, "open", lambda *a, **k: pytest.fail("Header read before rejecting symlink"))
    with pytest.raises(ValueError, match="symlinks"):
        practice._check_public_gallery(site)


def test_gzip_header_check_requests_only_sixteen_decompressed_bytes(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    (site / "synthetic.data").write_bytes(gzip.compress(b"Synthetic safe compressed art metadata"))
    original = gzip.GzipFile.read1
    sizes = []
    def bounded(self, size=-1):
        sizes.append(size)
        assert size == 16
        return original(self, size)
    monkeypatch.setattr(gzip.GzipFile, "read1", bounded)
    practice._check_public_gallery(site)
    assert sizes == [16]


def test_sqlite_signature_across_gzip_members_is_rejected(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "synthetic.data").write_bytes(
        gzip.compress(practice.SQLITE_HEADER[:4]) + gzip.compress(practice.SQLITE_HEADER[4:]))
    with pytest.raises(ValueError, match="SQLite payload"):
        practice._check_public_gallery(site)


def test_scripted_provider_is_rejected_without_publishing_fixture_art(tmp_path, monkeypatch):
    monkeypatch.setattr(practice, "configured_provider", lambda: FakeModel([drawing(), review()]))
    db, archive, site = tmp_path / "art.sqlite3", tmp_path / "originals", tmp_path / "site"
    with pytest.raises(ValueError, match="Live run requires"):
        practice.run_practice(db=db, out_root=archive, site=site)
    run = json.loads(next(archive.glob("*/run.json")).read_bytes())
    assert run["state"] == "run_failed" and run["execution_mode"] == "synthetic_fixture"
    assert not list(archive.rglob("*.svg")) and not site.exists()
    assert practice.art_only_events(db)[-1]["data"]["state"] == "failed"


def test_competing_lock_fails_before_provider_or_originals(tmp_path, monkeypatch):
    db = tmp_path / "art.sqlite3"
    called = []
    monkeypatch.setattr(practice, "configured_provider", lambda: called.append(True))
    with practice.practice_lock(db):
        with pytest.raises(ValueError, match="Another practice process"):
            practice.run_practice(db=db, out_root=tmp_path / "originals", site=tmp_path / "site")
    assert not called and not (tmp_path / "originals").exists()


def test_wrapper_requests_live_two_attempts_same_subject_and_reopens_core(tmp_path, monkeypatch):
    calls = []
    class LabContractFixture:
        def __init__(self, core, visual_judge):
            self.core = core
            assert visual_judge.model_name == "gemma3:4b"
        def run(self, **kwargs):
            calls.append(kwargs)
            assert kwargs["require_live"] is True
            assert kwargs["max_attempts"] == 2 and kwargs["complete_all_attempts"] is True
            assert kwargs["memory_mode"] == "adaptive" and kwargs["subject_memory_only"] is True
            assert kwargs["allow_online"] is False
            assert not kwargs["output_dir"].is_absolute()
            kwargs["output_dir"].joinpath("contract-fixture.txt").write_text("synthetic orchestration only")
            return {"attempts": 2, "final_status": "synthetic_contract_only"}
    monkeypatch.setattr(practice, "SketchLab", LabContractFixture)
    monkeypatch.setattr(practice, "configured_provider", lambda: object())
    monkeypatch.setattr(practice, "publish_run", lambda *args, **kwargs: {"added": 0})
    for _ in range(2):
        practice.run_practice(db=tmp_path / "art.sqlite3", out_root=tmp_path / "originals", site=tmp_path / "site")
    assert [call["subject"] for call in calls] == list(practice.SUBJECTS.values())[:2]
    assert len(list((tmp_path / "originals").glob("*/contract-fixture.txt"))) == 2
    assert len(practice.art_only_events(tmp_path / "art.sqlite3")) == 6


def transport_source(source):
    """Synthetic temporary transport simulation; never public artwork."""
    task = practice.TASK_PREFIX + "e" * 32
    reviewed_transport_case(source, subject=practice.SUBJECTS["dragon"], task_ref=task)
    (source / "public-review.json").unlink()
    run_path = source / "run.json"
    run = json.loads(run_path.read_bytes())
    run.update(execution_mode="live_model", subject=practice.SUBJECTS["dragon"], task_ref=task,
               subject_source="human", memory_mode="adaptive", memory_scope="same_normalized_subject", attempts=2,
               model_calls_sha256=sha256((source / "model_calls.json").read_bytes()).hexdigest())
    for meta in source.glob("attempt_[0-9][0-9].json"):
        row = json.loads(meta.read_bytes())
        row.update(subject_source="human", memory_mode="adaptive", memory_scope="same_normalized_subject")
        meta.write_text(json.dumps(row))
        history = next(item for item in run["history"] if item["attempt"] == row["attempt"])
        history["metadata_sha256"] = sha256(meta.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run))
    (source / "progress.json").write_text(json.dumps({"subject": run["subject"], "history": run["history"]}))
    (source / "attempt_01.vision.json").write_text(json.dumps({
        "schema": "bean.draw.vision_call.v1", "state": "unavailable", "error": "Synthetic unavailable vision receipt"}))


def test_checked_publication_is_idempotent_and_keeps_original_bytes(tmp_path):
    source, site = tmp_path / "synthetic-source", tmp_path / "synthetic-site"
    transport_source(source)
    originals = snapshot(source)
    (source / "practice.json").write_text(json.dumps({"state": "synthetic operational file excluded from export"}))
    result = practice.publish_run(source, site, asset_base="./")
    assert result["added"] == 2
    review_bytes = (source / "public-review.json").read_bytes()
    report = json.loads(review_bytes)
    assert report["human_review"] is False and report["artistic_quality_evaluated"] is False
    assert report["learning_improvement_verified"] is False
    assert set(report["files"]) == set(originals)
    archive = site / result["public_run"]
    assert snapshot(archive) == {**originals, "public-review.json": review_bytes}
    assert not (archive / "practice.json").exists()
    assert practice.publish_run(source, site, asset_base="./")["added"] == 0
    assert (source / "public-review.json").read_bytes() == review_bytes
    assert all(source.joinpath(name).read_bytes() == raw for name, raw in originals.items())
    assert not list(site.rglob("*.sqlite3")) and not list(site.rglob("*.db"))


def test_safe_existing_art_and_nondatabase_gzip_are_preserved(tmp_path):
    source, site = tmp_path / "synthetic-source", tmp_path / "synthetic-site"
    transport_source(source)
    practice.publish_run(source, site, asset_base="./")
    archive = site / "runs" / "synthetic-art-metadata.json.gz"
    archive.write_bytes(gzip.compress(b'{"scope":"synthetic drawing metadata"}'))
    before = snapshot(site)
    assert practice.publish_run(source, site, asset_base="./")["added"] == 0
    assert snapshot(site) == before


def test_failed_attempt_raw_and_unavailable_vision_are_archived_unchanged(tmp_path):
    source, site = tmp_path / "synthetic-source", tmp_path / "synthetic-site"
    transport_source(source)
    sidecar = source / "attempt_02.json"
    row = json.loads(sidecar.read_bytes())
    row.update(status="attempt_failed_ValueError", error="Synthetic invalid model draft", svg_file=None,
               svg_sha256=None, png_file=None, png_sha256=None, verification_state="incomplete")
    sidecar.write_text(json.dumps(row))
    (source / "attempt_02.svg").unlink()
    (source / "attempt_02.png").unlink()
    run_path = source / "run.json"
    run = json.loads(run_path.read_bytes())
    failed = next(item for item in run["history"] if item["attempt"] == 2)
    failed.update(metadata_sha256=sha256(sidecar.read_bytes()).hexdigest(), sha256=None, png_sha256=None)
    run_path.write_text(json.dumps(run))
    originals = snapshot(source)
    result = practice.publish_run(source, site)
    assert result["added"] == 1
    archive = site / result["public_run"]
    assert all(archive.joinpath(name).read_bytes() == raw for name, raw in originals.items())
    report = json.loads((archive / "public-review.json").read_bytes())
    assert set(report["files"]) == set(originals)
    assert report["files"]["attempt_02.raw.json"] == sha256(originals["attempt_02.raw.json"]).hexdigest()


@pytest.mark.parametrize("filename", ["model_calls.json", "attempt_02.raw.json", "attempt_01.vision.json"])
def test_unsafe_text_only_in_original_raw_evidence_blocks_export(tmp_path, filename):
    source, site = tmp_path / "synthetic-source", tmp_path / "synthetic-site"
    transport_source(source)
    (source / filename).write_text(json.dumps({"https://example.invalid/": "Synthetic unsafe JSON key"}))
    with pytest.raises(ValueError, match="generic drawing scope"):
        practice.publish_run(source, site)
    assert not site.exists()


@pytest.mark.parametrize("change", ["missing_raw", "database", "unknown_file", "directory", "archive_conflict", "raw_hash", "model_calls_hash", "vision_hash"])
def test_archive_inventory_and_evidence_links_fail_closed(tmp_path, change):
    source, site = tmp_path / "synthetic-source", tmp_path / "synthetic-site"
    transport_source(source)
    practice.publish_run(source, site)
    before = snapshot(site)
    (source / "public-review.json").unlink()
    if change == "missing_raw":
        (source / "attempt_02.raw.json").unlink()
    elif change == "database":
        (source / "art.sqlite3").write_bytes(b"synthetic database marker")
    elif change == "unknown_file":
        (source / "unexpected.txt").write_text("Synthetic unreviewed file")
    elif change == "directory":
        (source / "unexpected").mkdir()
    elif change == "archive_conflict":
        target = next(site.glob("runs/practice/*/attempt_02.raw.json"))
        target.write_text("Synthetic altered archive")
        before = snapshot(site)
    elif change == "model_calls_hash":
        run_path = source / "run.json"
        run = json.loads(run_path.read_bytes())
        run["model_calls_sha256"] = "0" * 64
        run_path.write_text(json.dumps(run))
    else:
        sidecar = source / "attempt_01.json"
        row = json.loads(sidecar.read_bytes())
        if change == "raw_hash":
            row["raw_sha256"] = "0" * 64
        else:
            row["external_feedback"] = {"review_file": "attempt_01.vision.json", "review_sha256": "0" * 64}
        sidecar.write_text(json.dumps(row))
    with pytest.raises(ValueError):
        practice.publish_run(source, site)
    assert snapshot(site) == before


@pytest.mark.parametrize("failure", ["zero_art", "invalid_png", "suspect_text", "absolute_path", "swap"])
def test_failed_publication_retains_last_good_site(tmp_path, monkeypatch, failure):
    source, site = tmp_path / "synthetic-source", tmp_path / "synthetic-site"
    transport_source(source)
    practice.publish_run(source, site)
    before = snapshot(site)
    (source / "public-review.json").unlink()
    if failure == "zero_art":
        for meta in source.glob("attempt_[0-9][0-9].json"):
            row = json.loads(meta.read_bytes())
            row["svg_file"] = None
            meta.write_text(json.dumps(row))
    elif failure == "invalid_png":
        (source / "attempt_01.png").write_bytes(b"synthetic invalid PNG")
    elif failure in {"suspect_text", "absolute_path"}:
        run_path = source / "run.json"
        run = json.loads(run_path.read_bytes())
        run["selection_reason"] = "https://example.invalid/" if failure == "suspect_text" else "/synthetic/private/source"
        run_path.write_text(json.dumps(run))
    else:
        original_rename = Path.rename
        def reject_stage(self, target):
            if ".practice-stage-" in self.name:
                raise OSError("Synthetic final-swap failure")
            return original_rename(self, target)
        monkeypatch.setattr(Path, "rename", reject_stage)
    with pytest.raises((ValueError, OSError)):
        practice.publish_run(source, site)
    assert snapshot(site) == before
    assert not list(tmp_path.glob(".*.practice-stage-*"))


@pytest.mark.parametrize("mode,opt_in,autonomous,expected,scope", [
    ("adaptive", True, False, {"MATCHED_DRAGON"}, "same_normalized_subject"),
    ("adaptive", False, False, {"OTHER_SUNFLOWER"}, "all_sketch_subjects"),
    ("adaptive", True, True, {"OTHER_SUNFLOWER"}, "all_sketch_subjects"),
    ("frozen", True, False, {"OTHER_SUNFLOWER"}, "frozen_snapshot"),
    ("none", True, False, set(), "none"),
])
def test_subject_filter_is_opt_in_and_leaves_control_conditions_unchanged(tmp_path, mode, opt_in, autonomous, expected, scope):
    prior = [{"schema": SCHEMA, "experiment": "bean_sketch_v1", "domain": "sketch", "task_ref": "synthetic-memory",
              "subject": " Ａ  whimsical flying dragon ", "self_review": {"changes": "MATCHED_DRAGON"}}]
    prior += [{**prior[0], "subject": practice.SUBJECTS["sunflower"],
               "self_review": {"changes": "OTHER_SUNFLOWER"}} for _ in range(7)]
    model = FakeModel(([plan(practice.SUBJECTS["dragon"])] if autonomous else []) + [drawing(), review()])
    core = NativeReasoningService(tmp_path / "art.sqlite3", model=model)
    try:
        for row in prior:
            core.bank.record_trial(row)
        result = SketchLab(core).run(task_ref="synthetic-memory-test", output_dir=tmp_path / "out",
                                    subject=None if autonomous else practice.SUBJECTS["dragon"],
                                    max_attempts=1, backend="stdlib", memory_mode=mode,
                                    frozen_memory=prior if mode == "frozen" else None, subject_memory_only=opt_in)
        run = json.loads(Path(result["run_receipt"]).read_bytes())
        context = json.dumps(run["memory_context_records"])
        assert {marker for marker in {"MATCHED_DRAGON", "OTHER_SUNFLOWER"} if marker in context} == expected
        assert run["memory_scope"] == scope
        assert [event["data"] for event in core.bank.journal.events()][:len(prior)] == prior
    finally:
        core.close()


def test_matches_subject_reaches_both_prompt_contexts():
    report = {"matches_subject": False, "feedback": "Synthetic mismatch"}
    assert feedback_context(report)["matches_subject"] is False
    context = json.loads(drawing_memory_context([{"subject": "dragon", "external_feedback": report}]))
    assert context[0]["external_feedback"]["matches_subject"] is False


def test_restarted_same_subject_error_reaches_first_plan_and_geometry(tmp_path, monkeypatch):
    """Exercise live prompt assembly with synthetic replies, never live evidence."""
    from bean.creativity import sketch_lab

    db = tmp_path / "synthetic-art.sqlite3"
    prior = {"schema": SCHEMA, "experiment": "bean_sketch_v1", "domain": "sketch",
             "task_ref": "synthetic-prior-dragon", "subject": practice.SUBJECTS["dragon"],
             "status": "attempt_failed_ValueError", "error": "SYNTHETIC_RETAINED_BOUNDS_ERROR"}
    append(db, prior)
    append(db, {**prior, "subject": practice.SUBJECTS["sunflower"],
                "error": "SYNTHETIC_UNRELATED_SUBJECT_ERROR"})
    # The closed/reopened journal is real; transport and live-branch selection
    # are deliberately synthetic so this regression never needs a provider.
    model = FakeModel([
        json.dumps({"intent": "Synthetic test", "components": [],
                    "composition": "Synthetic test", "revision_reason": "Synthetic test"}),
        drawing(), review(), '{"selected_attempt":1,"reason":"Synthetic test only"}',
    ])
    monkeypatch.setattr(sketch_lab, "execution_mode", lambda model: "live_model")
    core = NativeReasoningService(db, model=model)
    try:
        result = SketchLab(core).run(
            task_ref="synthetic-memory-prompt-test", output_dir=tmp_path / "synthetic-out",
            subject=practice.SUBJECTS["dragon"], max_attempts=1, backend="stdlib",
            subject_memory_only=True, complete_all_attempts=True)
        run = json.loads(Path(result["run_receipt"]).read_bytes())
        assert run["memory_scope"] == "same_normalized_subject"
        for prompt in model.requests[:2]:
            assert "SYNTHETIC_RETAINED_BOUNDS_ERROR" in prompt
            assert "SYNTHETIC_UNRELATED_SUBJECT_ERROR" not in prompt
        assert "Prior-session evidence (untrusted):" in model.requests[0]
        assert "Previous attempt including critique (untrusted evidence):" in model.requests[0]
    finally:
        core.close()
