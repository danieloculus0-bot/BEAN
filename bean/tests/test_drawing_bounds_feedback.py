"""Synthetic constraint-feedback tests, not evidence of improved drawing skill."""
from copy import deepcopy
import json

import pytest

from bean.creativity.artifacts import file_hash
from bean.creativity.sketch_lab import SketchLab, validate_shapes
from bean.learning import NativeReasoningService
from bean.tests.test_sketch_lab import FakeModel, drawing, review


@pytest.mark.parametrize("shape,bounds,intervals", [
    ({"type": "circle", "cx": 128, "cy": 256, "r": 30},
     "(98, 226, 158, 286)", "30 <= cx <= 226 and 30 <= cy <= 226"),
    ({"type": "rect", "x": 70, "y": 240, "w": 96, "h": 30},
     "(70, 240, 166, 270)", "0 <= x <= 160 and 0 <= y <= 226"),
    ({"type": "circle", "cx": 128, "cy": 128, "r": 140},
     "(-12, -12, 268, 268)", "140 <= cx <= 116 and 140 <= cy <= 116"),
])
def test_extent_error_keeps_actual_bounds_before_computed_legal_intervals(shape, bounds, intervals):
    original = deepcopy(shape)
    with pytest.raises(ValueError) as caught:
        validate_shapes([shape])
    message = str(caught.value)
    assert message.startswith("Drawing primitive 0 " + shape["type"] +
                              " extends outside 0..256 canvas; bounds (left,top,right,bottom)=" + bounds)
    assert intervals in message
    assert message.index(bounds) < message.index(intervals)
    if shape.get("r", 0) > 128:
        assert "intervals are empty" in message
    assert shape == original, "Constraint feedback must not repair model geometry"


@pytest.mark.parametrize("shape,intervals", [
    ({"type": "circle", "cx": 128, "cy": 256, "r": 30},
     "30 <= cx <= 226 and 30 <= cy <= 226"),
    ({"type": "rect", "x": 70, "y": 240, "w": 96, "h": 30},
     "0 <= x <= 160 and 0 <= y <= 226"),
])
def test_computed_limits_reach_revision_while_failed_original_stays_unchanged(tmp_path, shape, intervals):
    invalid = json.dumps({"description": "Synthetic out-of-bounds draft", "shapes": [shape]})
    model = FakeModel([invalid, drawing(), review()])
    core = NativeReasoningService(tmp_path / "synthetic.sqlite3", model=model)
    out = tmp_path / "originals"
    try:
        result = SketchLab(core).run(task_ref="synthetic-bounds-feedback", output_dir=out,
                                    subject="synthetic subject", max_attempts=2,
                                    complete_all_attempts=True, backend="stdlib")
        failed = json.loads((out / "attempt_01.json").read_bytes())
        assert failed["status"] == "attempt_failed_ValueError"
        assert intervals in failed["error"] and failed["error"] in model.requests[1]
        assert "r <= cx <= 256-r" in model.requests[0]
        assert "r <= cy <= 256-r" in model.requests[0]
        assert "x+w <= 256 and y+h <= 256" in model.requests[0]
        assert "Compute these limits from your own chosen sizes" in model.requests[0]
        assert failed["svg_file"] is None and failed["png_file"] is None
        assert not (out / "attempt_01.svg").exists() and not (out / "attempt_01.png").exists()
        raw = out / failed["raw_file"]
        assert file_hash(raw) == failed["raw_sha256"]
        assert json.loads(raw.read_bytes())[0]["response"] == invalid
        assert json.loads(json.loads(raw.read_bytes())[0]["response"])["shapes"] == [shape]
        assert result["history"][1]["sha256"], "Only the next independent fixture reply is rendered"
        trials = [event["data"] for event in core.bank.journal.events()
                  if event["data"].get("experiment") == "bean_sketch_v1"]
        assert trials[0]["error"] == failed["error"] and trials[0]["raw_sha256"] == failed["raw_sha256"]
    finally:
        core.close()
