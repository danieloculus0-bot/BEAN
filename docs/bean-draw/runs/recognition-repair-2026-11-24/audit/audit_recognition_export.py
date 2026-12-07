"""Verify a preserved drawing export without contacting a model or server.

Use the original pinned Git blobs for finite geometry validation, SVG output,
SVG safety validation and PNG rasterization. This is frozen artifact replay.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops

SOURCE = "e2249f55d951ac1eea352c40621618ada33ad370"
RUN_ID = "3a81dc17-074c-4dc1-b89a-c557f56ec362"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(original, repo, scratch):
    original, repo = Path(original), Path(repo)
    folder = original / "artifacts"
    export = json.loads((original / "export-hashes.json").read_text())
    actual = {str(p.relative_to(original)) for p in original.rglob("*")
              if p.is_file() and p.name != "export-hashes.json"}
    assert len(export) == 20 and set(export) == actual
    for name, expected in export.items():
        path = original / name
        assert not path.is_symlink() and path.resolve().is_relative_to(original.resolve())
        assert digest(path) == expected, name
    run = json.loads((folder / "run.json").read_text())
    assert run["source_git_sha"] == SOURCE and run["run_id"] == RUN_ID
    assert run["execution_mode"] == "live_model" and run["model_id"] == "qwen2.5:7b"
    assert run["subject_source"] == "human" and run["attempts"] == 3
    assert run["selected_attempt"] == 2 and run["state"] == "attempt_failed_ValueError"
    assert run["weights_updated"] is False and run["learning_improvement_verified"] is False
    blobs, modules = {}, []
    assert len(run["runtime_source_sha256"]) == 4
    for name, expected in run["runtime_source_sha256"].items():
        raw = subprocess.check_output(["git", "show", SOURCE + ":" + name], cwd=repo)
        assert hashlib.sha256(raw).hexdigest() == expected, name
        blobs[name] = raw
        modules.append({"path": name, "sha256": expected, "matches_pinned_git_blob": True})

    # Execute only exact function definitions from the hash-verified sketch blob.
    # Do not construct SketchLab, providers or Core, which could write live state.
    tree = ast.parse(blobs["bean/creativity/sketch_lab.py"])
    wanted = {"decode", "coord", "_shape_coord", "validate_shapes", "draw_svg"}
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
    assert {node.name for node in functions} == wanted
    scope = {"json": json, "math": math, "Path": Path, "ET": ET, "hashlib": hashlib}
    exec(compile(ast.Module(body=functions, type_ignores=[]), "pinned-sketch-functions", "exec"), scope)

    # The pinned rasterizer imports the pinned gallery validator by module name.
    # Loading that module defines functions; its CLI main is never invoked.
    gallery = types.ModuleType("scripts.build_bean_draw_gallery")
    exec(compile(blobs["scripts/build_bean_draw_gallery.py"], "pinned-svg-validator", "exec"), gallery.__dict__)
    sys.modules[gallery.__name__] = gallery
    artifacts = types.ModuleType("pinned_artifacts")
    exec(compile(blobs["bean/creativity/artifacts.py"], "pinned-artifacts", "exec"), artifacts.__dict__)

    calls = json.loads((folder / "model_calls.json").read_text())
    assert len(calls) == 9 and digest(folder / "model_calls.json") == run["model_calls_sha256"]
    context = json.dumps(run["memory_context_records"], ensure_ascii=False, sort_keys=True, allow_nan=False)
    assert hashlib.sha256(context.encode()).hexdigest() == run["memory_context_sha256"]
    assert len(run["memory_context_records"]) == 2
    assert all(row["task_ref"] == "contabo-pilot-20261124" for row in run["memory_context_records"])
    attempts, feedback_delivery = [], []
    for history in run["history"]:
        number = history["attempt"]
        sidecar = folder / ("attempt_%02d.json" % number)
        row = json.loads(sidecar.read_text())
        assert digest(sidecar) == history["metadata_sha256"]
        assert row["run_id"] == RUN_ID and row["source_git_sha"] == SOURCE
        assert row["journal_tip"] == history["journal_tip"] and row["subject"] == run["subject"]
        raw = folder / row["raw_file"]
        assert digest(raw) == row["raw_sha256"]
        attempt_calls = json.loads(raw.read_text())
        assert all(call in calls for call in attempt_calls)
        draw = next(call for call in attempt_calls if call["prompt"].startswith("Draw your chosen subject, "))
        drawing = scope["decode"](draw["response"]["raw_text"])
        assert context in draw["prompt"]
        result = {"attempt": number, "status": row["status"], "sidecar_sha256": digest(sidecar),
                  "raw_sha256": digest(raw), "raw_calls_present_in_model_calls": True,
                  "prior_pilot_context_delivered_to_geometric_prompt": True,
                  "recorded_journal_tip": row["journal_tip"]}
        if number == 3:
            try:
                scope["validate_shapes"](drawing["shapes"])
            except ValueError as exc:
                assert "ValueError: " + str(exc) == row["error"]
            else:
                raise AssertionError("Failed original geometry unexpectedly validated")
            assert row["svg_file"] is None and row["png_file"] is None
            assert not (folder / "attempt_03.svg").exists() and not (folder / "attempt_03.png").exists()
            result.update(failure_reproduced_exactly=row["error"], svg_present=False, png_present=False)
        else:
            svg, png = folder / row["svg_file"], folder / row["png_file"]
            assert digest(svg) == row["svg_sha256"] == history["sha256"]
            assert digest(png) == row["png_sha256"] == history["png_sha256"]
            replay_svg, replay_png = scratch / svg.name, scratch / png.name
            scope["draw_svg"](drawing["shapes"], replay_svg, "stdlib")
            assert replay_svg.read_bytes() == svg.read_bytes()
            artifacts.rasterize(svg, replay_png)
            with Image.open(png) as actual_png, Image.open(replay_png) as replay:
                assert actual_png.size == replay.size == (512, 512)
                assert ImageChops.difference(actual_png.convert("RGB"), replay.convert("RGB")).getbbox() is None
            feedback = row["external_feedback"]
            vision = folder / feedback["review_file"]
            assert digest(vision) == feedback["review_sha256"]
            report = json.loads(vision.read_text())
            assert report["image_sha256"] == report["report"]["image_sha256"] == row["png_sha256"]
            assert report["subject"] == row["subject"]
            assert report["model_id"] == feedback["model_id"] == "gemma3:4b"
            assert report["model_digest"] == feedback["model_digest"]
            assert json.loads(report["raw_response"]) == report["targeted_report"]
            assert json.loads(report["raw_blind_response"]) == report["blind_report"]
            result.update(svg_sha256=digest(svg), png_sha256=digest(png),
                          vision_receipt_sha256=digest(vision), model_shapes_to_svg="exact_bytes",
                          local_png_rerender="identical_RGB_pixels", model_reported_scores=feedback["scores"],
                          model_reported_satisfactory=feedback["satisfactory"],
                          target_aware_prose=report["targeted_report"]["feedback"],
                          self_reported_satisfied=row["self_review"]["satisfied"])
        attempts.append(result)
        if number > 1:
            previous = json.loads((folder / ("attempt_%02d.json" % (number - 1))).read_text())
            prior = previous["external_feedback"]
            for prefix in ("Plan an original line drawing", "Draw your chosen subject, "):
                prompt = next(call["prompt"] for call in attempt_calls if call["prompt"].startswith(prefix))
                # Prior evidence was embedded with json.dumps' ASCII escaping.
                quoted_feedback = json.dumps(prior["feedback"])[1:-1]
                assert quoted_feedback in prompt and prior["image_sha256"] in prompt
                feedback_delivery.append({"attempt": number, "prompt_kind": prefix,
                                          "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                                          "previous_image_feedback_and_hash_delivered": True})
    return {"schema": "bean.draw.recognition_repair.local_audit.v1",
            "observed_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_git_sha": SOURCE, "run_id": RUN_ID,
            "scope": "Preserved file hashes, pinned-source geometry/SVG/pixel replay, linked image-review receipts and feedback delivery; no new generation or live provider call.",
            "export_hashes_verified": len(export), "export_hashes_sha256": digest(original / "export-hashes.json"),
            "source_modules": modules, "sketch_functions_replayed": sorted(wanted),
            "model_calls": len(calls), "attempts": attempts, "feedback_delivery": feedback_delivery,
            "prior_pilot_memory_records": len(run["memory_context_records"]),
            "memory_context_sha256": run["memory_context_sha256"],
            "selected_attempt": run["selected_attempt"], "final_recorded_state": run["state"],
            "weights_updated": False, "learning_improvement_verified": False,
            "human_aesthetic_evaluation_available": False,
            "raw_model_blobs_locally_available_for_independent_rehash": False,
            "independently_authenticated_provider_identity": False,
            "new_model_generation_performed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="frozen-replay-", dir=args.report.parent) as temporary:
        result = audit(args.original, args.repo, Path(temporary))
    args.report.write_text(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    print(json.dumps({"export_hashes_verified": result["export_hashes_verified"],
                      "runtime_modules_verified": len(result["source_modules"]),
                      "valid_attempts_replayed": 2, "third_failure_reproduced": True,
                      "new_model_generation_performed": False}))


if __name__ == "__main__":
    main()
