"""Calibrate the existing pixel reviewer on identical images with different labels.

This does not generate drawings or certify human labels. Review the original
PNGs before declaring matching and unrelated labels. Outputs are separate from
the source artwork and historical journals.
"""
import argparse
import json
from pathlib import Path
import random

from .artifacts import OllamaVisionReviewer, file_hash, write_json


def run_calibration(manifest, output, reviewer, *, seed=20261206):
    """Run paired title controls; preserve failed calls and exact receipts."""
    manifest = Path(manifest).resolve()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data.get("schema") != "bean.draw.recognition_calibration.v1":
        raise ValueError("Unsupported calibration manifest")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("At least one reviewed image is required")
    labels = []
    seen = set()
    for case in cases:
        path = (manifest.parent / case["png"]).resolve()
        digest = file_hash(path)
        if digest != case["image_sha256"] or digest in seen:
            raise ValueError("Image digest mismatch or duplicate image")
        seen.add(digest)
        reviewer_id = case.get("label_reviewer")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip():
            raise ValueError("Explicit label reviewer required")
        positive = case.get("matching_subject")
        negatives = case.get("unrelated_subjects")
        if not isinstance(negatives, list) or not negatives:
            raise ValueError("At least one unrelated subject required")
        subjects = negatives if positive is None else [positive, *negatives]
        if any(not isinstance(s, str) or not 1 <= len(s.strip()) <= 120 for s in subjects):
            raise ValueError("Invalid calibration subject")
        if len({s.strip().casefold() for s in subjects}) != len(subjects):
            raise ValueError("Duplicate calibration subjects")
        for subject in subjects:
            labels.append((path, digest, subject, positive is not None and subject == positive))
    random.Random(seed).shuffle(labels)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / "manifest.json").write_bytes(manifest.read_bytes())
    rows = []
    for number, (source, digest, subject, expected_match) in enumerate(labels, 1):
        directory = output / ("%04d" % number)
        directory.mkdir()
        png = directory / "original.png"
        png.write_bytes(source.read_bytes())
        row = {"image_sha256": digest, "subject": subject, "expected_match": expected_match}
        try:
            if file_hash(png) != digest:
                raise ValueError("Source image changed after manifest validation")
            report = reviewer(png, subject)
            row["report"] = report
            receipt = png.with_suffix(".vision.json")
            if (report.get("image_sha256") != digest or report.get("kind") != "vision_model"
                    or not receipt.is_file()
                    or report.get("review_file") != receipt.name
                    or report.get("review_sha256") != file_hash(receipt)):
                raise ValueError("No hash-bound model review")
            record = json.loads(receipt.read_text(encoding="utf-8"))
            if (record.get("subject") != subject or record.get("image_sha256") != digest
                    or record.get("state") != "model_reported_pixel_review"
                    or record.get("report", {}).get("scores") != report.get("scores")
                    or record.get("model_digest") != report.get("model_digest")):
                raise ValueError("Review receipt does not bind this label and score")
            score = report.get("scores", {}).get("subject_recognition")
            if type(score) is not int or not 0 <= score <= 4:
                raise ValueError("Missing valid recognition score")
            row.update(state="scored", recognition=score,
                       false_recognition=not expected_match and score > 0)
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            row.update(state="unavailable", error=str(exc)[:500])
        rows.append(row)
        write_json(directory / "result.json", row)
    negatives = [r for r in rows if not r["expected_match"]]
    positives = [r for r in rows if r["expected_match"]]
    valid = [r for r in rows if r["state"] == "scored"]
    failures = [r for r in negatives if r.get("false_recognition")]
    summary = {
        "schema": "bean.draw.recognition_calibration.result.v1",
        "seed": seed, "manifest_sha256": file_hash(output / "manifest.json"),
        "negative_count": len(negatives), "positive_count": len(positives),
        "scored_count": len(valid), "unavailable_count": len(rows) - len(valid),
        "false_recognition_count": len(failures),
        "negative_control_pass": (not failures and len(valid) == len(rows)),
        "positive_control_pass": (all(r.get("recognition", -1) >= 3 for r in positives)
                                  if positives else None),
        "label_truth_independently_authenticated": False,
        "learning_improvement_verified": False,
        "rows": rows,
    }
    write_json(output / "summary.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--vision-model", required=True)
    parser.add_argument("--seed", type=int, default=20261206)
    args = parser.parse_args()
    result = run_calibration(args.manifest, args.out,
                             OllamaVisionReviewer(args.vision_model), seed=args.seed)
    print(json.dumps(result, indent=2))
    return 0 if result["negative_control_pass"] and result["positive_control_pass"] is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
