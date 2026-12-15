"""Synthetic contract tests only; these do not establish real recognition."""
import json

import pytest

from bean.creativity.artifacts import file_hash, write_json
from bean.creativity.drawing_review_calibration import run_calibration


@pytest.fixture
def manifest(tmp_path):
    image = tmp_path / "original.png"
    image.write_bytes(b"synthetic same-byte fixture, not a real image")
    path = tmp_path / "input.json"
    write_json(path, {
        "schema": "bean.draw.recognition_calibration.v1",
        "cases": [{"png": image.name, "image_sha256": file_hash(image),
                   "label_reviewer": "synthetic fixture",
                   "matching_subject": "a teapot",
                   "unrelated_subjects": ["a bicycle", "a lighthouse"]}],
    })
    return path


def fake_reviewer(scores, *, wrong_subject=False):
    def review(png, subject):
        digest = file_hash(png)
        report = {"image_sha256": digest, "kind": "vision_model",
                  "model_digest": "a" * 64,
                  "scores": {"subject_recognition": scores[subject]}}
        receipt = png.with_suffix(".vision.json")
        write_json(receipt, {"subject": "incorrect" if wrong_subject else subject,
                             "image_sha256": digest, "state": "model_reported_pixel_review",
                             "model_digest": report["model_digest"], "report": report})
        return {**report, "review_file": receipt.name, "review_sha256": file_hash(receipt)}
    return review


def test_wrong_label_credit_fails_and_original_bytes_are_unchanged(manifest, tmp_path):
    before = file_hash(tmp_path / "original.png")
    out = tmp_path / "calibration"
    result = run_calibration(manifest, out,
        fake_reviewer({"a teapot": 4, "a bicycle": 2, "a lighthouse": 0}))
    assert result["false_recognition_count"] == 1
    assert not result["negative_control_pass"]
    assert result["positive_control_pass"]
    assert not result["learning_improvement_verified"]
    assert file_hash(tmp_path / "original.png") == before
    assert all(file_hash(p) == before for p in out.glob("*/original.png"))
    assert len(list(out.glob("*/original.vision.json"))) == 3
    with pytest.raises(FileExistsError):
        run_calibration(manifest, out, None)


def test_zero_wrong_label_credit_passes_narrow_control(manifest, tmp_path):
    result = run_calibration(manifest, tmp_path / "out",
        fake_reviewer({"a teapot": 3, "a bicycle": 0, "a lighthouse": 0}))
    assert result["negative_control_pass"]
    assert result["positive_control_pass"]
    assert result["scored_count"] == 3
    assert not result["label_truth_independently_authenticated"]


def test_misbound_receipts_fail_closed(manifest, tmp_path):
    result = run_calibration(manifest, tmp_path / "out",
        fake_reviewer({"a teapot": 3, "a bicycle": 0, "a lighthouse": 0},
                      wrong_subject=True))
    assert result["unavailable_count"] == 3
    assert not result["negative_control_pass"]
    assert not result["positive_control_pass"]


def test_manifest_tampering_rejected_before_output(manifest, tmp_path):
    (tmp_path / "original.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest mismatch"):
        run_calibration(manifest, tmp_path / "out", None)
    assert not (tmp_path / "out").exists()


def test_negative_only_does_not_claim_positive_calibration(manifest, tmp_path):
    data = json.loads(manifest.read_text())
    data["cases"][0]["matching_subject"] = None
    write_json(manifest, data)
    result = run_calibration(manifest, tmp_path / "out",
        fake_reviewer({"a bicycle": 0, "a lighthouse": 0}))
    assert result["negative_control_pass"]
    assert result["positive_control_pass"] is None
    assert result["positive_count"] == 0
