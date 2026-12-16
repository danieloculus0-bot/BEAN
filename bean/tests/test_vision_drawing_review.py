"""Synthetic transport contracts; never evidence of genuine vision or artwork.

These tests patch the existing transport methods to inspect actual PNG payloads.
Published/live drawing runs must use the unpatched local provider and retain
its own receipts. Optional image dependencies are required only by pixel tests.
"""
from base64 import b64decode
import json
from pathlib import Path
import subprocess

import pytest

from bean.creativity.artifacts import (
    OllamaVisionReviewer, file_hash, validate_feedback,
)
from bean.creativity.drawing_benchmark import _validate_vision_receipt, execute, protocol
from bean.creativity.sketch_lab import SketchLab, draw_svg
from bean.learning import NativeReasoningService
from bean.tests.test_sketch_lab import FakeModel, drawing, review
from bean.voice.ollama import OllamaClient


@pytest.fixture
def pixel_preview(tmp_path):
    try:
        import cairosvg  # noqa: F401 - real local pixels required by these tests
        from PIL import Image  # noqa: F401
    except (ImportError, OSError) as exc:
        pytest.skip("Optional PNG renderer unavailable: " + str(exc))
    from bean.creativity.artifacts import rasterize
    svg = tmp_path / "synthetic-transport.svg"
    png = svg.with_suffix(".png")
    draw_svg([{"type": "line", "x1": 20, "y1": 30, "x2": 210, "y2": 190}],
             svg, "stdlib")
    rasterize(svg, png)
    return png


def install_synthetic_vision_transport(monkeypatch, *, reply=None,
                                       available=True, vision=True, blind_reply=None):
    """Explicit synthetic transport that records the image-bearing request."""
    calls = []
    outcome = reply if reply is not None else {
        "recognized_subject": "Unconnected lines; intended subject unclear",
        "observations": "A black diagonal mark on a white canvas",
        "feedback": "The visible outline does not make the requested object recognizable.",
        "matches_subject": False,
        "scores": {"spatial_coherence": 1, "subject_recognition": 0, "composition": 1},
    }

    def fake_json(self, route, body=None):
        calls.append((route, body))
        if route == "/api/tags":
            return {"models": ([{"name": "synthetic-vision-fixture", "digest": "b" * 64}]
                               if available else [])}
        if route == "/api/show":
            return {"capabilities": ["completion", "vision"] if vision else ["completion"]}
        raise AssertionError("Unexpected synthetic test route: " + route)

    def fake_chat(self, model, messages, **kwargs):
        calls.append(("chat_json", {"model": model, "messages": messages, **kwargs}))
        first_pass = sum(route == "chat_json" for route, _ in calls) == 1
        active = blind_reply if blind_reply is not None and first_pass else outcome
        if first_pass and blind_reply is None and isinstance(active, dict):
            active = {key: value for key, value in active.items() if key != "matches_subject"}
        if isinstance(active, Exception):
            raise active
        return active if isinstance(active, str) else json.dumps(active)

    monkeypatch.setattr(OllamaClient, "_json", fake_json)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)
    return calls


def test_actual_png_bytes_sent_and_review_identity_retained(pixel_preview, monkeypatch):
    calls = install_synthetic_vision_transport(monkeypatch)
    evaluator = OllamaVisionReviewer("synthetic-vision-fixture")
    result = evaluator(pixel_preview, "a synthetic test object")
    sent = [body for route, body in calls if route == "chat_json"]
    assert len(sent) == 2
    for request in sent:
        assert request["model"] == "synthetic-vision-fixture"
        assert b64decode(request["messages"][0]["images"][0]) == pixel_preview.read_bytes()
        assert "ATTACHED IMAGE" in request["messages"][0]["content"]
        assert request["schema"]["properties"]["scores"]["required"]
    first_prompt = sent[0]["messages"][0]["content"]
    second_prompt = sent[1]["messages"][0]["content"]
    assert "a synthetic test object" not in first_prompt
    assert "without a title or claimed subject" in first_prompt
    assert "a synthetic test object" in second_prompt
    assert "A black diagonal mark on a white canvas" not in second_prompt
    assert "matches_subject" not in sent[0]["schema"]["properties"]
    assert sent[1]["schema"]["properties"]["matches_subject"] == {"type": "boolean"}
    assert "matches_subject" in sent[1]["schema"]["required"]
    assert "matches_subject" in second_prompt
    assert result["kind"] == "vision_model"
    assert result["satisfactory"] is False
    assert result["independently_authenticated"] is False
    assert result["image_sha256"] == file_hash(pixel_preview)
    assert result["provider_kind"] == "ollama"
    assert result["model_id"] == "synthetic-vision-fixture"
    assert result["model_digest"] == "b" * 64
    assert result["recognized_subject"].startswith("Unconnected lines")
    assert result["observations"] == "A black diagonal mark on a white canvas"
    receipt = pixel_preview.with_suffix(".vision.json")
    assert result["review_file"] == receipt.name
    assert result["review_sha256"] == file_hash(receipt)
    retained = json.loads(receipt.read_text())
    assert retained["state"] == "model_reported_pixel_review"
    assert retained["image_sha256"] == result["image_sha256"]
    assert json.loads(retained["raw_response"])["scores"] == result["scores"]
    assert json.loads(retained["raw_blind_response"])["scores"] == result["scores"]
    assert retained["blind_report"]["observations"] == result["observations"]
    assert retained["targeted_report"]["scores"] == result["scores"]
    assert result["evaluation_protocol"] == "blind_then_targeted_min_v3"
    assert result["score_rule"] == "minimum_of_blind_object_clarity_and_targeted_scores_with_target_match_not_authenticated_truth"
    assert result["matches_subject"] is False
    normalized = validate_feedback(result, pixel_preview)
    assert normalized["model_digest"] == "b" * 64
    assert normalized["evaluation_protocol"] == result["evaluation_protocol"]
    assert normalized["score_rule"] == result["score_rule"]
    assert normalized["blind_recognized_subject"] == result["recognized_subject"]
    assert normalized["blind_observations"] == result["observations"]
    assert normalized["matches_subject"] is False


def test_target_request_does_not_depend_on_blind_hypothesis_or_scores(pixel_preview, monkeypatch):
    """Synthetic review replies vary; the target gets only the same image/claim."""
    requests = []
    for index, score in enumerate((1, 4)):
        blind = {"recognized_subject": f"SYNTHETIC_BLIND_LABEL_{index}",
                 "observations": f"SYNTHETIC_BLIND_OBSERVATION_{index}",
                 "feedback": f"SYNTHETIC_BLIND_FEEDBACK_{index}",
                 "scores": {"spatial_coherence": score,
                            "subject_recognition": score, "composition": score}}
        target = synthetic_target_report()
        calls = install_synthetic_vision_transport(monkeypatch, reply=target, blind_reply=blind)
        png = pixel_preview.with_name(f"synthetic-review-{index}.png")
        png.write_bytes(pixel_preview.read_bytes())
        result = OllamaVisionReviewer("synthetic-vision-fixture")(png, "a synthetic claimed subject")
        sent = [body for route, body in calls if route == "chat_json"]
        assert len(sent) == 2
        for request in sent:
            assert len(request["messages"]) == 1
            assert b64decode(request["messages"][0]["images"][0]) == png.read_bytes()
        target_prompt = sent[1]["messages"][0]["content"]
        assert "a synthetic claimed subject" in target_prompt
        assert "a synthetic claimed subject" not in sent[0]["messages"][0]["content"]
        assert all(blind[key] not in target_prompt for key in
                   ("recognized_subject", "observations", "feedback"))
        assert '"scores"' not in target_prompt
        assert result["scores"]["subject_recognition"] == 0
        assert result["satisfactory"] is False
        assert result["scores"]["composition"] == score
        record = json.loads(png.with_suffix(".vision.json").read_text())
        assert record["blind_report"] == blind
        assert record["targeted_report"] == target
        requests.append(sent[1])
    assert requests[0] == requests[1], "Blind replies must not condition the target request"


@pytest.mark.parametrize("value", [None, 0, "false"])
def test_v3_feedback_requires_explicit_boolean_target_match(pixel_preview, monkeypatch, value):
    install_synthetic_vision_transport(monkeypatch)
    result = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "a synthetic claim")
    result["evaluation_protocol"] = "blind_then_targeted_min_v3"
    if value is None:
        result.pop("matches_subject")
    else:
        result["matches_subject"] = value
    with pytest.raises(ValueError, match="Target match must be a boolean"):
        validate_feedback(result, pixel_preview)


@pytest.mark.parametrize("available,vision,reason", [
    (False, True, "not installed"),
    (True, False, "image capability"),
])
def test_unavailable_or_text_only_provider_cannot_claim_vision(
        pixel_preview, monkeypatch, available, vision, reason):
    calls = install_synthetic_vision_transport(monkeypatch, available=available, vision=vision)
    report = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "test object")
    assert report["state"] == "unavailable"
    assert reason in report["reason"]
    assert not any(route == "chat_json" for route, _ in calls)
    receipt = json.loads(pixel_preview.with_suffix(".vision.json").read_text())
    assert receipt["state"] == "unavailable"
    assert receipt["image_sha256"] == file_hash(pixel_preview)
    assert "report" not in receipt


@pytest.mark.parametrize("response", [
    "not JSON",
    "[]",
    {"recognized_subject": "unclear", "observations": "lines", "feedback": "Unclear shape.",
     "scores": {"spatial_coherence": 1, "subject_recognition": 0}},
    {"recognized_subject": "unclear", "observations": "lines", "feedback": "Unclear shape.",
     "scores": {"spatial_coherence": 1, "subject_recognition": 5, "composition": 1}},
    {"recognized_subject": "unclear", "observations": "lines", "feedback": "Unclear shape.",
     "scores": {"spatial_coherence": True, "subject_recognition": 0, "composition": 1}},
    {"feedback": "Missing required observations and recognized subject.",
     "scores": {"spatial_coherence": 1, "subject_recognition": 0, "composition": 1}},
    {"recognized_subject": "unclear", "observations": "", "feedback": "Empty observation.",
     "scores": {"spatial_coherence": 1, "subject_recognition": 0, "composition": 1}},
    RuntimeError("synthetic provider unreachable"),
])
def test_bad_or_failed_provider_report_is_preserved_as_unavailable(
        pixel_preview, monkeypatch, response):
    install_synthetic_vision_transport(monkeypatch, reply=response)
    result = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "test object")
    assert result["state"] == "unavailable"
    assert result.get("satisfactory") is not True
    receipt = json.loads(pixel_preview.with_suffix(".vision.json").read_text())
    assert receipt["state"] == "unavailable" and receipt["error"]
    assert "report" not in receipt
    if not isinstance(response, Exception):
        assert "raw_blind_response" in receipt


def test_injected_transport_cannot_be_counted_as_live_review(pixel_preview):
    class SyntheticTransport:
        def _json(self, *args, **kwargs):
            raise AssertionError("Rejected transport must not be called")
        def chat_json(self, *args, **kwargs):
            raise AssertionError("Rejected transport must not be called")
    report = OllamaVisionReviewer("synthetic-vision-fixture", client=SyntheticTransport())(
        pixel_preview, "test object")
    assert report["state"] == "unavailable"
    assert "Injected vision transport" in report["reason"]
    assert json.loads(pixel_preview.with_suffix(".vision.json").read_text())["state"] == "unavailable"


def test_model_satisfaction_is_derived_from_all_three_scores(pixel_preview, monkeypatch):
    install_synthetic_vision_transport(monkeypatch, reply={
        "recognized_subject": "a synthetic object", "observations": "Test response only",
        "feedback": "Synthetic rating contract, not a genuine visual observation.",
        "satisfactory": False,
        "matches_subject": True,
        "scores": {"spatial_coherence": 3, "subject_recognition": 4, "composition": 3},
    })
    report = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "test object")
    assert report["satisfactory"] is True
    assert report["independently_authenticated"] is False


def synthetic_target_report(**changes):
    """Deliberately contradictory fixture, never a real visual judgment."""
    return {"recognized_subject": "a synthetic lever diagram",
            "observations": "Synthetic test response only.",
            "feedback": "Synthetic target mismatch; numeric scores intentionally contradict it.",
            "matches_subject": False,
            "scores": {"spatial_coherence": 4, "subject_recognition": 4, "composition": 4},
            **changes}


@pytest.mark.parametrize("matches", [False, True])
def test_explicit_target_match_controls_recognition_and_binds_receipt(
        pixel_preview, monkeypatch, matches):
    target = synthetic_target_report(matches_subject=matches)
    blind = {key: value for key, value in target.items() if key != "matches_subject"}
    install_synthetic_vision_transport(monkeypatch, reply=target, blind_reply=blind)
    png = pixel_preview.with_name("attempt_01.png")
    png.write_bytes(pixel_preview.read_bytes())
    result = OllamaVisionReviewer("synthetic-vision-fixture")(png, "a synthetic coast")
    assert result["scores"]["subject_recognition"] == (4 if matches else 0)
    assert result["satisfactory"] is matches
    assert result["matches_subject"] is matches
    assert result["independently_authenticated"] is False
    record = json.loads(png.with_suffix(".vision.json").read_text())
    assert record["evaluation_protocol"] == "blind_then_targeted_min_v3"
    assert json.loads(record["raw_response"]) == record["targeted_report"] == target
    assert json.loads(record["raw_blind_response"]) == record["blind_report"] == blind
    assert record["targeted_report"]["scores"]["subject_recognition"] == 4
    row = {"attempt": 1, "subject": "a synthetic coast", "png_sha256": file_hash(png),
           "external_feedback": result}
    _validate_vision_receipt(row, png.parent, "synthetic-vision-fixture")


@pytest.mark.parametrize("invalid_match", [None, 0, 1, "false", [], {}])
def test_missing_or_nonboolean_target_match_is_unavailable(
        pixel_preview, monkeypatch, invalid_match):
    target = synthetic_target_report(matches_subject=invalid_match)
    if invalid_match is None:
        target.pop("matches_subject")
    blind = {key: value for key, value in target.items() if key != "matches_subject"}
    install_synthetic_vision_transport(monkeypatch, reply=target, blind_reply=blind)
    result = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "a synthetic coast")
    assert result["state"] == "unavailable"
    record = json.loads(pixel_preview.with_suffix(".vision.json").read_text())
    assert json.loads(record["raw_response"]) == target
    assert record["blind_report"] == blind
    assert "report" not in record


@pytest.mark.parametrize("evaluation_protocol", ["blind_then_targeted_min_v2", "blind_then_targeted_min_v3"])
@pytest.mark.parametrize("tamper", ["recognition", "satisfactory", "match_binding",
                                    "missing_match", "nonboolean_match", "feedback_match_type"])
def test_target_match_receipt_recomputes_mismatch_after_hash_rebinding(
        pixel_preview, monkeypatch, tamper, evaluation_protocol):
    target = synthetic_target_report()
    install_synthetic_vision_transport(monkeypatch, reply=target)
    png = pixel_preview.with_name("attempt_01.png")
    png.write_bytes(pixel_preview.read_bytes())
    result = OllamaVisionReviewer("synthetic-vision-fixture")(png, "a synthetic coast")
    receipt = png.with_suffix(".vision.json")
    record = json.loads(receipt.read_text())
    # Construct an explicitly synthetic historical v2 or current v3 receipt;
    # never rewrite a genuine archived model receipt.
    for value in (record, record["report"], result):
        value["evaluation_protocol"] = evaluation_protocol
    receipt.write_text(json.dumps(record))
    result["review_sha256"] = file_hash(receipt)
    row = {"attempt": 1, "subject": "a synthetic coast", "png_sha256": file_hash(png),
           "external_feedback": result}
    original_bytes = receipt.read_bytes()
    _validate_vision_receipt(row, png.parent, "synthetic-vision-fixture")
    assert receipt.read_bytes() == original_bytes
    if tamper == "recognition":
        for report in (record["report"], result):
            report["scores"]["subject_recognition"] = 4
    elif tamper == "satisfactory":
        for report in (record["report"], result):
            report["satisfactory"] = True
    elif tamper == "match_binding":
        for report in (record["report"], result):
            report["matches_subject"] = True
    elif tamper == "feedback_match_type":
        result["matches_subject"] = 0
    else:
        if tamper == "missing_match":
            record["targeted_report"].pop("matches_subject")
        else:
            record["targeted_report"]["matches_subject"] = 0
        record["raw_response"] = json.dumps(record["targeted_report"])
    receipt.write_text(json.dumps(record))
    result["review_sha256"] = file_hash(receipt)
    row = {"attempt": 1, "subject": "a synthetic coast", "png_sha256": file_hash(png),
           "external_feedback": result}
    with pytest.raises(ValueError):
        _validate_vision_receipt(row, png.parent, "synthetic-vision-fixture")


def test_real_pixel_review_feedback_reaches_next_drawing_prompt(tmp_path, pixel_preview, monkeypatch):
    install_synthetic_vision_transport(monkeypatch)
    model = FakeModel([drawing(), review(), drawing(), review()])
    core = NativeReasoningService(tmp_path / "core.sqlite3", model=model)
    try:
        result = SketchLab(core, visual_judge=OllamaVisionReviewer("synthetic-vision-fixture")).run(
            task_ref="synthetic-vision-revision", output_dir=tmp_path / "attempts",
            subject="a synthetic test object", max_attempts=2,
            complete_all_attempts=True, backend="stdlib")
        assert result["attempts"] == 2
        assert "does not make the requested object recognizable" in model.requests[2]
        assert "synthetic-vision-fixture" in model.requests[2]
        for attempt in (1, 2):
            row = json.loads((tmp_path / "attempts" / ("attempt_%02d.json" % attempt)).read_text())
            assert row["execution_mode"] == "synthetic_fixture"
            assert row["external_feedback"]["model_digest"] == "b" * 64
            raw = tmp_path / "attempts" / row["external_feedback"]["review_file"]
            assert file_hash(raw) == row["external_feedback"]["review_sha256"]
            assert row["independent_visual_verification"] is False
    finally:
        core.close()


def test_automatic_vision_model_forwarded_to_every_matched_process(tmp_path):
    commands = []
    def unavailable(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 2, "", "synthetic unavailable test")
    result = execute(protocol(["a teapot"], ["a sailboat"], attempts=2),
                     tmp_path / "benchmark", vision_model="synthetic-vision-fixture",
                     runner=unavailable)
    assert len(commands) == 4
    assert all(command[command.index("--vision-model") + 1] == "synthetic-vision-fixture"
               for command in commands)
    assert all("--require-live" in command for command in commands)
    assert result["learning_improvement_verified"] is False
    assert all(row["process_returncode"] == 2 for row in result["outcomes"])


def test_title_bias_cannot_raise_score_above_blind_object_clarity(pixel_preview, monkeypatch):
    blind = {
        "recognized_subject": "unclear", "observations": "Disconnected abstract marks.",
        "feedback": "No coherent object is recognizable without a title.",
        "scores": {"spatial_coherence": 1, "subject_recognition": 0, "composition": 2},
    }
    biased_target = {
        "recognized_subject": "a synthetic test dragon", "observations": "Biased fixture only.",
        "feedback": "The supplied title seems to fit; this is a synthetic bias test.",
        "matches_subject": True,
        "scores": {"spatial_coherence": 4, "subject_recognition": 4, "composition": 1},
    }
    calls = install_synthetic_vision_transport(monkeypatch, reply=biased_target, blind_reply=blind)
    result = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "a synthetic test dragon")
    assert result["scores"] == {"spatial_coherence": 1, "subject_recognition": 0, "composition": 1}
    assert result["recognized_subject"] == "unclear"
    assert result["observations"] == "Disconnected abstract marks."
    assert result["satisfactory"] is False
    assert "Title-blind review: " + blind["feedback"] in result["feedback"]
    assert "Target-aware review: " + biased_target["feedback"] in result["feedback"]
    sent = [body for route, body in calls if route == "chat_json"]
    assert len(sent) == 2
    assert "a synthetic test dragon" not in sent[0]["messages"][0]["content"]
    assert "a synthetic test dragon" in sent[1]["messages"][0]["content"]
    assert "Disconnected abstract marks." not in sent[1]["messages"][0]["content"]
    assert sent[0]["messages"][0]["images"] == sent[1]["messages"][0]["images"]
    evidence = json.loads(pixel_preview.with_suffix(".vision.json").read_text())
    assert json.loads(evidence["raw_blind_response"]) == blind
    assert json.loads(evidence["raw_response"]) == biased_target
    assert evidence["blind_report"] == blind
    assert evidence["targeted_report"] == biased_target
    assert evidence["report"]["scores"] == result["scores"]
    assert evidence["report"]["evaluation_protocol"] == "blind_then_targeted_min_v3"


def test_failed_second_pass_retains_first_pass_without_claiming_final_review(pixel_preview, monkeypatch):
    blind = {"recognized_subject": "unclear", "observations": "Only a line is visible.",
             "feedback": "Object unclear.",
             "scores": {"spatial_coherence": 1, "subject_recognition": 0, "composition": 1}}
    install_synthetic_vision_transport(monkeypatch, reply="malformed second pass", blind_reply=blind)
    result = OllamaVisionReviewer("synthetic-vision-fixture")(pixel_preview, "test object")
    assert result["state"] == "unavailable"
    evidence = json.loads(pixel_preview.with_suffix(".vision.json").read_text())
    assert evidence["state"] == "unavailable"
    assert evidence["blind_report"] == blind
    assert json.loads(evidence["raw_blind_response"]) == blind
    assert evidence["raw_response"] == "malformed second pass"
    assert "report" not in evidence
