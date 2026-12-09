"""Synthetic memory-delivery contracts, not evidence of artistic learning.

The model replies below are labeled fixtures. The tests inspect actual Core
SQLite persistence and the prompts delivered after reopening separate Python
processes; generated test SVGs are never published as genuine artwork.
"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from bean.creativity import sketch_lab
from bean.learning import NativeReasoningService
from bean.tests.test_sketch_lab import FakeModel, drawing, review


ROOT = Path(__file__).resolve().parents[2]


def large_trial(subject, task_ref, attempt, marker):
    """Realistic verbose vision provenance that previously filled the prefix."""
    return {
        "schema": "bean.adaptive_lab026.v1",
        "experiment": "bean_sketch_v1", "domain": "sketch",
        "task_ref": task_ref, "attempt": attempt, "subject": subject,
        "status": "host_reported_not_satisfactory",
        "error": "Synthetic retained validation observation " + "detail " * 80,
        "self_review": {"changes": marker + " self-critique " * 180},
        "external_feedback": {
            "state": "host_reported_pixel_review", "kind": "vision_model",
            "evaluator": "synthetic-memory-context-fixture",
            "provider_kind": "ollama", "model_id": "synthetic-vision-fixture",
            "model_digest": "b" * 64, "image_sha256": "c" * 64,
            "evaluation_protocol": "blind_then_targeted_min_v1",
            "recognized_subject": "unclear " + marker,
            "observations": marker + " disconnected visible marks " * 140,
            "feedback": marker + " needs recognizable relationships " * 160,
            "scores": {"spatial_coherence": 1, "subject_recognition": 0,
                       "composition": 1},
            "satisfactory": False,
        },
    }


def test_context_retains_newest_feedback_as_complete_bounded_json():
    prior = [large_trial("a teapot", "old-training", i, "OLD_TEAPOT")
             for i in range(1, 6)]
    prior.append(large_trial("a cat", "heldout-cat", 2, "NEW_CAT_EVIDENCE_猫"))
    original = deepcopy(prior)
    context = sketch_lab.drawing_memory_context(prior, budget=2400)
    records = json.loads(context)
    assert len(context) <= 2400
    assert isinstance(records, list) and records
    assert records[0]["subject"] == "a cat"
    assert records[0]["task_ref"] == "heldout-cat"
    assert records[0]["attempt"] == 2
    assert "NEW_CAT_EVIDENCE_猫" in context
    assert records[0]["external_feedback"]["scores"]["subject_recognition"] == 0
    assert prior == original, "Retrieval must not rewrite the evidence journal data"


def test_context_keeps_both_moderate_reviews_and_their_conflicting_evidence():
    """A later target-aware sentence must survive a longer blind-review prefix."""
    prior = []
    for attempt, marker, matches, recognition in (
            (1, "SYNTHETIC_NO_TARGET_EVIDENCE", False, 0),
            (2, "SYNTHETIC_TARGET_MISMATCH_DESPITE_SCORE", True, 4)):
        # These wholly synthetic reports deliberately preserve a contradiction;
        # the memory formatter must not invent an interpretation or fix a score.
        feedback = (("Title-blind review: " + "Synthetic visible marks. " * 10)[:255]
                    + " Target-aware review: " + marker)
        assert 280 <= len(feedback) <= 330
        prior.append({
            "subject": "a synthetic flower field", "task_ref": "synthetic-medium-review",
            "attempt": attempt,
            "status": "host_reported_satisfactory" if matches else "host_reported_not_satisfactory",
            "self_review": {"changes": "", "satisfied": False},
            "external_feedback": {
                "feedback": feedback, "observations": "Synthetic circles and straight marks.",
                "recognized_subject": "a synthetic unrelated object",
                "evaluator": "synthetic-vision-review-fixture", "model_id": "synthetic-vision",
                "model_digest": "b" * 64, "image_sha256": "c" * 64,
                "evaluation_protocol": "blind_then_targeted_min_v2", "matches_subject": matches,
                "scores": {"spatial_coherence": 3, "subject_recognition": recognition,
                           "composition": 3},
            },
        })
    original = deepcopy(prior)
    context = sketch_lab.drawing_memory_context(prior)
    records = json.loads(context)
    assert len(context) <= 2400
    assert [row["attempt"] for row in records] == [2, 1]
    for record, trial in zip(records, reversed(prior)):
        actual, expected = record["external_feedback"], trial["external_feedback"]
        assert actual["feedback"] == expected["feedback"]
        assert actual["matches_subject"] is expected["matches_subject"]
        assert actual["scores"] == expected["scores"]
    assert prior == original


@pytest.mark.parametrize("budget", [2, 350, 900, 2400])
def test_long_feedback_remains_bounded_without_mutating_originals(budget):
    prior = [large_trial("synthetic subject", "synthetic-long-review", i, "SYNTHETIC_NEWEST")
             for i in range(1, 9)]
    original = deepcopy(prior)
    context = sketch_lab.drawing_memory_context(prior, budget=budget)
    records = json.loads(context)
    assert len(context) <= budget
    assert [row["attempt"] for row in records] == sorted(
        (row["attempt"] for row in records), reverse=True)
    if records:
        assert records[0]["attempt"] == 8
    assert prior == original


def test_frozen_snapshot_and_empty_memory_do_not_acquire_later_feedback():
    frozen = [large_trial("a teapot", "training", i, "TRAINING_FEEDBACK")
              for i in (1, 2)]
    frozen_before = deepcopy(frozen)
    adaptive = frozen + [large_trial("a cat", "heldout-cat", 1, "NEW_CAT_FEEDBACK")]
    frozen_context = sketch_lab.drawing_memory_context(frozen)
    adaptive_context = sketch_lab.drawing_memory_context(adaptive)
    assert "NEW_CAT_FEEDBACK" in adaptive_context
    assert "NEW_CAT_FEEDBACK" not in frozen_context
    assert adaptive_context != frozen_context
    assert frozen == frozen_before
    assert json.loads(sketch_lab.drawing_memory_context([])) == []


def _child(code, *args):
    completed = subprocess.run([sys.executable, "-c", code, *map(str, args)],
                               cwd=ROOT, text=True, capture_output=True,
                               check=True, timeout=60)
    return json.loads(completed.stdout)


def _append_in_new_process(db, fixture_path):
    return _child("""
import json, sys
from bean.learning import NativeReasoningService
core = NativeReasoningService(sys.argv[1])
try:
    for data in json.load(open(sys.argv[2], encoding='utf-8')):
        core.bank.record_trial(data)
    core.bank.journal.verify()
    print(json.dumps({'events': len(core.bank.journal.events())}))
finally:
    core.close()
""", db, fixture_path)


def test_restarted_memory_delivers_complete_computed_bounds_guidance(tmp_path):
    """Synthetic failed trials survive restart; no genuine artwork is generated."""
    prior = []
    for attempt, y in enumerate((256, 250, 240, 230), 1):
        with pytest.raises(ValueError) as caught:
            sketch_lab.validate_shapes([{"type": "circle", "cx": 128, "cy": y, "r": 30}])
        error = str(caught.value)
        assert "30 <= cy <= 226" in error
        prior.append({
            "schema": "bean.adaptive_lab026.v1", "experiment": "bean_sketch_v1",
            "domain": "sketch", "subject": "a synthetic subject",
            "task_ref": "synthetic-prior-bounds", "attempt": attempt,
            "status": "attempt_failed_ValueError", "error": error,
            "self_review": {}, "external_feedback": {"state": "unavailable"},
        })
    original = deepcopy(prior)
    source = tmp_path / "synthetic.sqlite3"
    fixture_path = tmp_path / "synthetic-prior.json"
    fixture_path.write_text(json.dumps(prior), encoding="utf-8")
    assert _append_in_new_process(source, fixture_path)["events"] == 4

    result = _child("""
import json, sys
from pathlib import Path
from bean.creativity import sketch_lab
from bean.learning import NativeReasoningService
from bean.tests.test_sketch_lab import FakeModel
plan = json.dumps({'intent': 'Synthetic test only', 'components': ['synthetic component'],
                   'composition': 'Synthetic test only', 'revision_reason': 'Synthetic test only'})
model = FakeModel([plan, 'Synthetic deliberately invalid drawing reply'])
assert sketch_lab.execution_mode(model) == 'synthetic_fixture'
# Test-local live-branch assembly only; no require-live provider gate is changed.
sketch_lab.execution_mode = lambda model: 'live_model'
core = NativeReasoningService(sys.argv[1], model=model)
try:
    sketch_lab.SketchLab(core).run(task_ref='synthetic-after-restart',
        output_dir=sys.argv[2], subject='a synthetic subject', max_attempts=1,
        backend='stdlib', subject_memory_only=True)
    receipt = json.loads((Path(sys.argv[2]) / 'run.json').read_text())
    prior = [e['data'] for e in core.bank.journal.events()
             if e['data'].get('task_ref') == 'synthetic-prior-bounds']
    print(json.dumps({'requests': model.requests, 'context': receipt['memory_context_records'],
                      'context_sha256': receipt['memory_context_sha256'], 'prior': prior}))
finally:
    core.close()
""", source, tmp_path / "synthetic-out")
    records = result["context"]
    context = json.dumps(records, ensure_ascii=False, sort_keys=True, allow_nan=False)
    assert len(context) <= 2400
    assert result["context_sha256"] == sha256(context.encode()).hexdigest()
    assert [row["attempt"] for row in records] == [4, 3, 2, 1]
    assert [row["error"] for row in records] == [row["error"] for row in reversed(prior)]
    planning, geometry = result["requests"]
    assert planning.startswith("Plan an original line drawing")
    assert geometry.startswith("Draw your chosen subject")
    assert all(row["error"] in prompt for row in prior for prompt in (planning, geometry))
    assert result["prior"] == original
    assert json.loads(fixture_path.read_text()) == original


def test_separate_processes_deliver_recent_feedback_to_second_heldout_prompt(tmp_path):
    """Actual persisted retrieval differs; no score/learning claim is inferred."""
    training = [large_trial("a teapot", "training", i, "TEAPOT_TRAINING_ONLY")
                for i in (1, 2)]
    earlier_heldout = [large_trial("a cat", "heldout-cat", i, "CAT_AFTER_RESTART")
                       for i in (1, 2)]
    training_path, cat_path = tmp_path / "training.json", tmp_path / "cat.json"
    training_path.write_text(json.dumps(training), encoding="utf-8")
    cat_path.write_text(json.dumps(earlier_heldout), encoding="utf-8")
    frozen_path = tmp_path / "frozen-memory.json"
    frozen_path.write_text(json.dumps(training), encoding="utf-8")
    source = tmp_path / "source.sqlite3"
    assert _append_in_new_process(source, training_path)["events"] == 2
    assert _append_in_new_process(source, cat_path)["events"] == 4

    reader = """
import json, sys
from pathlib import Path
from bean.learning import NativeReasoningService
from bean.creativity.sketch_lab import SketchLab
from bean.tests.test_sketch_lab import FakeModel, drawing, review
db, out, mode, frozen_file = sys.argv[1:]
model = FakeModel([drawing(), review()])
core = NativeReasoningService(db, model=model)
try:
    SketchLab(core).run(task_ref='benchmark-heldout-' + mode + '-02',
                        output_dir=out, subject='a sailboat', max_attempts=1,
                        backend='stdlib', memory_mode=mode,
                        frozen_memory=json.load(open(frozen_file, encoding='utf-8'))
                        if mode == 'frozen' else None)
    run = json.loads((Path(out) / 'run.json').read_text())
    print(json.dumps({'requests': model.requests,
                      'context': run.get('memory_context_records'),
                      'context_sha256': run['memory_context_sha256']}))
finally:
    core.close()
"""
    results = {}
    for mode in ("adaptive", "frozen", "none"):
        db = tmp_path / (mode + ".sqlite3")
        with sqlite3.connect(source) as original, sqlite3.connect(db) as copy:
            original.backup(copy)
        results[mode] = _child(reader, db, tmp_path / mode, mode, frozen_path)

    adaptive, frozen, none = (results[x] for x in ("adaptive", "frozen", "none"))
    # These are the actual drawing prompts received by separate fixture model
    # instances after Core reopening, rather than inferred retrieval counters.
    assert "CAT_AFTER_RESTART" in adaptive["requests"][0]
    assert "CAT_AFTER_RESTART" not in frozen["requests"][0]
    assert "TEAPOT_TRAINING_ONLY" in frozen["requests"][0]
    assert "CAT_AFTER_RESTART" not in none["requests"][0]
    assert "TEAPOT_TRAINING_ONLY" not in none["requests"][0]
    assert adaptive["requests"][0] != frozen["requests"][0]
    assert adaptive["context_sha256"] != frozen["context_sha256"]
    assert none["context_sha256"] == sha256(b"[]").hexdigest()
    assert isinstance(adaptive["context"], list)
    assert adaptive["context"][0]["subject"] == "a cat"
    assert all(row["subject"] == "a teapot" for row in frozen["context"])
    assert none["context"] == []
    # Reading an adaptive journal must not contaminate the frozen snapshot.
    assert json.loads(frozen_path.read_text()) == training


def _description_drawing(description):
    reply = json.loads(drawing())
    reply["description"] = description
    return json.dumps(reply)


def test_337_character_model_description_keeps_original_text_and_renders(tmp_path):
    try:
        import cairosvg  # noqa: F401 - positive preview test needs actual pixels
        from PIL import Image  # noqa: F401
    except (ImportError, OSError) as exc:
        pytest.skip("Optional local PNG renderer unavailable: " + str(exc))
    description = ("Synthetic extended model description. " * 12)[:337]
    assert len(description) == 337
    model = FakeModel([_description_drawing(description), review()])
    core = NativeReasoningService(tmp_path / "core.sqlite3", model=model)
    try:
        result = sketch_lab.SketchLab(core).run(
            task_ref="synthetic-long-description", output_dir=tmp_path / "out",
            subject="a bicycle", max_attempts=1, backend="stdlib")
        row = json.loads(Path(result["history"][0]["metadata"]).read_text())
        assert row["description"] == description
        assert row["verification_state"] == "artifacts_verified"
        assert row["svg_file"] and row["png_file"]
        assert row["execution_mode"] == "synthetic_fixture"
        png = tmp_path / "out" / row["png_file"]
        assert sha256(png.read_bytes()).hexdigest() == row["png_sha256"]
        with Image.open(png) as image:
            image.load()
            assert image.format == "PNG" and image.size == (512, 512)
        calls = json.loads((tmp_path / "out" / row["raw_file"]).read_text())
        assert json.loads(calls[0]["response"])["description"] == description
    finally:
        core.close()


def test_description_above_1000_characters_retains_failed_response(tmp_path):
    description = "Synthetic description " + "x" * 1001
    model = FakeModel([_description_drawing(description)])
    core = NativeReasoningService(tmp_path / "core.sqlite3", model=model)
    try:
        result = sketch_lab.SketchLab(core).run(
            task_ref="synthetic-description-over-budget", output_dir=tmp_path / "out",
            subject="a bicycle", max_attempts=1, backend="stdlib")
        row = json.loads(Path(result["history"][0]["metadata"]).read_text())
        assert row["status"] == "attempt_failed_ValueError"
        assert row["error"]
        assert row["svg_file"] is None and row["png_file"] is None
        calls = json.loads((tmp_path / "out" / row["raw_file"]).read_text())
        assert json.loads(calls[0]["response"])["description"] == description
        trials = [event["data"] for event in core.bank.journal.events()
                  if event["data"].get("experiment") == "bean_sketch_v1"]
        assert len(trials) == 1 and trials[0]["status"] == row["status"]
    finally:
        core.close()
