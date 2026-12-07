"""Publication regressions using preserved generic art, never new model runs."""
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scripts import check_bean_draw_gallery as sweep

SITE = Path(__file__).resolve().parents[2] / "docs" / "bean-draw"


def source_response(url, **kwargs):
    path = urlsplit(url).path.split("/bean-draw/", 1)[1]
    return (SITE / path).read_bytes()


def test_sweep_checks_all_preserved_artifacts_without_claiming_artistic_success(monkeypatch):
    pytest.importorskip("PIL")
    pytest.importorskip("cairosvg")
    monkeypatch.setattr(sweep, "read_url", source_response)
    result = sweep.check_gallery("https://gallery.example/bean-draw/", source=SITE, browser=False)
    index = json.loads((SITE / "index.json").read_text())
    assert result["state"] == "passed"
    assert result["live_drawings"] == sum(e["origin"] == "live_model_artifact_verified" for e in index["entries"])
    assert result["artifact_files_checked"] == len(sweep.artifact_paths(index))
    assert result["source_bytes_matched"] is True
    assert result["browser"]["state"] == "not_requested"
    assert result["artistic_quality_verified"] is False
    assert result["learning_improvement_verified"] is False


def test_sweep_rejects_a_zero_drawing_public_index(monkeypatch):
    def response(url, **kwargs):
        if url.endswith("index.json"):
            index = json.loads(source_response(url))
            index["entries"] = [e for e in index["entries"] if e["origin"] == "synthetic_fixture"]
            return json.dumps(index).encode()
        return source_response(url)
    monkeypatch.setattr(sweep, "read_url", response)
    with pytest.raises(ValueError, match="zero genuine"):
        sweep.check_gallery("https://gallery.example/bean-draw/", browser=False)


def test_sweep_rejects_actual_published_bytes_that_differ_from_source(monkeypatch):
    def response(url, **kwargs):
        raw = source_response(url)
        return raw + b" " if url.endswith("index.html") else raw
    monkeypatch.setattr(sweep, "read_url", response)
    with pytest.raises(ValueError, match="differs from source: index.html"):
        sweep.check_gallery("https://gallery.example/bean-draw/", source=SITE, browser=False)


def test_sweep_rejects_a_tampered_public_artifact(monkeypatch):
    def response(url, **kwargs):
        raw = source_response(url)
        return raw + b" " if url.endswith(".svg") else raw
    monkeypatch.setattr(sweep, "read_url", response)
    with pytest.raises(ValueError, match="SVG hash mismatch"):
        sweep.check_gallery("https://gallery.example/bean-draw/", browser=False)


def test_sweep_never_follows_untrusted_external_asset_paths():
    for path in ("../private.json", "https://elsewhere.example/file.png", "entries/../../secret"):
        with pytest.raises(ValueError, match="Unsafe"):
            sweep.artifact_paths({"schema": "bean.draw.gallery.v1", "entries": [{"png": path}]})


def test_browser_failure_cannot_be_reported_as_a_pass(monkeypatch):
    pytest.importorskip("PIL")
    pytest.importorskip("cairosvg")
    monkeypatch.setattr(sweep, "read_url", source_response)
    def unavailable(*args):
        raise RuntimeError("Browser unavailable")
    monkeypatch.setattr(sweep, "browser_check", unavailable)
    with pytest.raises(RuntimeError, match="Browser unavailable"):
        sweep.check_gallery("https://gallery.example/bean-draw/")
