"""Public-safe reviewable SVG pipeline regression tests."""
import base64
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread

import pytest

from scripts.build_bean_draw_gallery import curate, render_static_gallery, validate_svg
from scripts.run_bean_draw_fixture import make_demo


def test_gallery_captures_real_core_fixture_and_is_idempotent(tmp_path):
    source = tmp_path / "generated"
    site = tmp_path / "site" / "bean-draw"
    result = make_demo(source)
    assert result["attempts"] == 2
    assert all(Path(row["svg"]).exists() for row in result["history"])
    for attempt in (1, 2):
        metadata = json.loads((source / ("attempt_%02d.json" % attempt)).read_text())
        svg = (source / ("attempt_%02d.svg" % attempt)).read_bytes()
        assert metadata["schema"] == "bean.draw.attempt.v1"
        assert metadata["provider_kind"] == "synthetic_fixture"
        assert metadata["journal_tip"]
        assert metadata["svg_sha256"] == sha256(svg).hexdigest()
        assert metadata["independent_visual_verification"] is False

    first = curate(source, site)
    assert first["added"] == 2
    assert first["entries"] == 2
    second = curate(source, site)
    assert second["added"] == 0
    index = json.loads((site / "index.json").read_text())
    assert len(index["entries"]) == 2
    assert all(entry["origin"] == "synthetic_fixture" for entry in index["entries"])
    assert all((site / entry["svg"]).is_file() for entry in index["entries"])
    assert all(entry["independent_visual_verification"] is False
               for entry in index["entries"])
    for entry in index["entries"]:
        svg = (site / entry["svg"]).read_bytes()
        validate_svg(svg)
        assert entry["sha256"] == sha256(svg).hexdigest()


def test_gallery_rejects_tampered_svg(tmp_path):
    source = tmp_path / "source"
    make_demo(source)
    (source / "attempt_01.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><circle cx="10" cy="10" r="3"/></svg>')
    with pytest.raises(ValueError, match="no longer matches"):
        curate(source, tmp_path / "site")


@pytest.mark.parametrize("svg", [
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://test.example/a"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
    b'<not-svg></not-svg>',
])
def test_gallery_rejects_active_svg(svg):
    with pytest.raises(ValueError):
        validate_svg(svg)


def test_missing_sidecars_fail_closed(tmp_path):
    with pytest.raises(ValueError, match="No BEAN sketch attempt"):
        curate(tmp_path, tmp_path / "site")


def test_checked_in_showcase_art_matches_committed_receipts():
    """Static Pages examples must be the exact CI-generated fixture bytes."""
    import hashlib
    root = Path(__file__).resolve().parents[2] / "docs" / "bean-draw"
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    assert index["schema"] == "bean.draw.gallery.v1"
    assert len(index["entries"]) >= 2
    for row in index["entries"]:
        svg = root / row["svg"]
        descriptor = json.loads((root / row["metadata"]).read_text(encoding="utf-8"))
        raw = svg.read_bytes()
        validate_svg(raw)
        assert hashlib.sha256(raw).hexdigest() == row["sha256"]
        assert descriptor["sha256"] == row["sha256"]
        assert descriptor["origin"] == row["origin"]
        assert row["independent_visual_verification"] is False


class GalleryDocument(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.in_gallery = False
        self.cards, self.images, self.links = [], [], []
        self.histories, self.dates = {}, []
        self.current_history = None
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id") == "gallery":
            self.in_gallery = True
        if attrs.get("id") == "empty":
            self.in_gallery = False
        if not self.in_gallery:
            return
        if "history-track" in attrs.get("class", "").split():
            self.current_history = attrs["data-subject"]
            self.histories[self.current_history] = []
        if tag == "article" and attrs.get("class") == "card":
            self.cards.append(attrs)
            self.histories[self.current_history].append(attrs["data-entry-id"])
        elif tag == "time":
            self.dates.append(attrs)
        elif tag == "img":
            self.images.append(attrs)
        elif tag == "a":
            self.links.append(attrs)


def expected_history_key(row):
    """Independent token-based expectation for the growing published index."""
    subject = row.get("subject") or row.get("title") or "Untitled"
    words = set(re.findall(r"[a-z]+", subject.lower()))
    for forms, label in (({"dragon", "dragons"}, "Dragon"),
                         ({"sunflower", "sunflowers"}, "Sunflower"),
                         ({"mountain", "mountains"}, "Mountains")):
        if words & forms:
            return "family:" + label
    return "subject:" + subject


def test_gallery_has_visible_originals_before_javascript_or_index_fetch():
    site = Path(__file__).resolve().parents[2] / "docs" / "bean-draw"
    listing = json.loads((site / "index.json").read_text())
    markup = (site / "index.html").read_text()
    document = GalleryDocument(markup)
    live = [row for row in listing["entries"] if row["origin"] == "live_model_artifact_verified"]
    assert live and len(document.cards) == len(document.images) == len(live)
    by_id = {row["id"]: row for row in live}
    assert {card["data-entry-id"] for card in document.cards} == set(by_id)
    assert {key: len(value) for key, value in document.histories.items()} == Counter(
        expected_history_key(row) for row in live)
    for identities in document.histories.values():
        stamps = [datetime.fromisoformat(by_id[key]["created_at_utc"]) for key in identities]
        assert stamps == sorted(stamps)
    assert len(document.dates) == len(live)
    for image, card in zip(document.images, document.cards):
        row = by_id[card["data-entry-id"]]
        # Exact original PNG bytes survive an offline HTML-only preview.
        assert image["src"].startswith("data:image/png;base64,")
        assert base64.b64decode(image["src"].split(",", 1)[1]) == (site / row["png"]).read_bytes()
        assert row["title"] in image["alt"] and "attempt " + str(row["attempt"]) in image["alt"]
        assert any(link["href"] == "https://danieloculus0-bot.github.io/BEAN/bean-draw/" + row["metadata"]
                   for link in document.links)
    captions = re.findall(r'<div class="caption">(.*?)</article>', markup, re.S)
    assert all("LIVE MODEL" not in caption and "ARTIFACT HASHES" not in caption
               and "unverified" not in caption and "<time datetime=" in caption for caption in captions)
    styles = " ".join(re.findall(r"<style>(.*?)</style>", markup, flags=re.S))
    # Every six-digit UI color is neutral. Artifact images are unchanged.
    for color in re.findall(r"#[a-fA-F0-9]{6}(?![a-fA-F0-9])", styles):
        assert color[1:3] == color[3:5] == color[5:7]
    assert "--bg:#000000" in styles and ".card .art{height:274px;background:#ffffff" in styles


def test_static_gallery_escapes_model_text_and_is_repeatable(tmp_path):
    """Synthetic transport text tests HTML safety, never artistic capability."""
    source, site = tmp_path / "source", tmp_path / "site"
    report = reviewed_transport_case(source)
    curate(source, site, review=report)
    template = Path(__file__).resolve().parents[2] / "docs" / "bean-draw" / "index.html"
    (site / "index.html").write_text(template.read_text())
    listing = json.loads((site / "index.json").read_text())
    hostile_text = '</script><img src=x onerror="alert(1)">'
    listing["entries"][0]["title"] = hostile_text
    listing["entries"][0]["subject"] = hostile_text
    descriptor = site / listing["entries"][0]["metadata"]
    descriptor.write_text(json.dumps(listing["entries"][0]))
    (site / "index.json").write_text(json.dumps(listing))
    original_index = (site / "index.json").read_bytes()
    assert render_static_gallery(site) == 2
    first = (site / "index.html").read_bytes()
    assert render_static_gallery(site) == 2 and (site / "index.html").read_bytes() == first
    assert (site / "index.json").read_bytes() == original_index
    markup = first.decode()
    assert hostile_text not in markup
    assert len(GalleryDocument(markup).images) == 2
    bundled = re.search(r'<script id="gallery-data" type="application/json">(.*?)</script>', markup, re.S)[1]
    assert json.loads(bundled) == listing


@pytest.mark.parametrize("javascript_enabled", [False, True])
def test_single_html_gallery_keeps_drawings_when_index_is_unavailable(tmp_path, javascript_enabled):
    """Browser regression with actual preserved image bytes and a failed index.

    All external images and index requests fail: this tests page behavior,
    not external deployment or model execution.
    """
    playwright = pytest.importorskip("playwright.sync_api")
    site = Path(__file__).resolve().parents[2] / "docs" / "bean-draw"
    markup = (site / "index.html").read_text()
    standalone = tmp_path / "single.html"
    standalone.write_text(markup)
    listing = json.loads((site / "index.json").read_text())
    live = [row for row in listing["entries"] if row["origin"] == "live_model_artifact_verified"]
    live_count = len(live)
    with playwright.sync_playwright() as manager:
        try:
            browser = manager.chromium.launch(headless=True, args=["--no-sandbox"])
        except playwright.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("Optional Playwright Chromium binary is not installed")
            raise
        context = browser.new_context(java_script_enabled=javascript_enabled, offline=True,
                                      viewport={"width": 390, "height": 844})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(standalone.as_uri())
        assert page.locator("#gallery .card").count() == live_count
        assert page.locator("#gallery img").evaluate_all(
            "images => images.every(image => image.complete && image.naturalWidth > 0)")
        assert page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(0, 0, 0)"
        assert page.locator(".history-track").count() == len({expected_history_key(row) for row in live})
        assert page.locator(".history-track").evaluate_all(
            "rows => rows.every(row => row.children.length < 2 || row.scrollWidth > row.clientWidth)")
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        assert page.locator("html").evaluate("el => el.scrollHeight > innerHeight")
        dragon = page.locator('[data-subject="family:Dragon"]')
        dragon.evaluate("row => row.scrollLeft = 150")
        assert dragon.evaluate("row => row.scrollLeft") == 150
        if javascript_enabled:
            assert "bundled published drawings" in page.locator("#load-status").inner_text()
            page.locator("#gallery .card").first.click()
            assert page.locator("#detail").get_attribute("open") is not None
            assert page.locator("#detail-image").evaluate("image => image.complete && image.naturalWidth > 0")
            page.locator("#close").click()
            page.select_option("#filter", "synthetic_fixture")
            assert page.locator("#gallery .card").count() == 2
            assert "SYNTHETIC TEST FIXTURE" in page.locator("#gallery").inner_text()
        else:
            assert page.locator("#filter").is_disabled()
        assert not errors
        browser.close()


@pytest.mark.parametrize("asset_base", [None, "./", "https://danieloculus0-bot.github.io/BEAN/bean-draw/"])
def test_gallery_asset_base_and_cli_keep_compatible_destinations(tmp_path, asset_base):
    source, site = tmp_path / "source", tmp_path / "site"
    review = reviewed_transport_case(source)
    site.mkdir()
    template = Path(__file__).resolve().parents[2] / "docs" / "bean-draw" / "index.html"
    (site / "index.html").write_text(template.read_text())
    ref = "c" * 40
    curate(source, site, review=review, asset_ref=ref, asset_base=asset_base)
    expected = asset_base or "https://raw.githubusercontent.com/danieloculus0-bot/BEAN/" + ref + "/docs/bean-draw/"
    assert 'name="bean-draw-public-asset-base" content="' + expected + '"' in (site / "index.html").read_text()
    args = [sys.executable, "scripts/build_bean_draw_gallery.py", "--site", str(site),
            "--refresh-html", "--asset-ref", ref]
    if asset_base is not None:
        args.extend(["--asset-base", asset_base])
    result = subprocess.run(args, cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["static_live_cards"] == 2
    assert all(link["href"].startswith(expected) for link in GalleryDocument(
        (site / "index.html").read_text()).links)


@pytest.mark.parametrize("asset_base", [
    "", "/", "../", "http://danieloculus0-bot.github.io/BEAN/bean-draw/",
    "https://danieloculus0-bot.github.io/BEAN/bean-draw/?view=1",
    "https://danieloculus0-bot.github.io/BEAN/bean-draw/#art",
    "https://danieloculus0-bot.github.io.evil.example/BEAN/bean-draw/",
    "https://user@danieloculus0-bot.github.io/BEAN/bean-draw/",
])
def test_bad_gallery_asset_base_is_rejected_before_any_write(tmp_path, asset_base):
    source, site = tmp_path / "source", tmp_path / "site"
    make_demo(source)
    with pytest.raises(ValueError, match="asset base"):
        curate(source, site, asset_base=asset_base)
    assert not site.exists()


def test_history_grouping_preserves_exact_subjects_and_chronology(tmp_path):
    """Entirely synthetic transport data; never additional published artwork."""
    site = tmp_path / "site"
    site.mkdir()
    template = Path(__file__).resolve().parents[2] / "docs" / "bean-draw" / "index.html"
    (site / "index.html").write_text(template.read_text())
    cases = [
        ("A resting dragon", "2026-11-23T12:00:00Z"),
        ("A flying DRAGON", "2026-11-20T12:00:00Z"),
        ("A dragonfly by a reed", "2026-11-21T12:00:00Z"),
        ("Sunflowers in a pot", "2026-11-21T12:00:00Z"),
        ("A snow-covered mountain", "2026-11-21T12:00:00Z"),
        ("A quiet lake", "2026-11-21T12:00:00Z"),
        ("A quiet lake at dusk", "2026-11-21T12:00:00Z"),
    ]
    for index, (subject, stamp) in enumerate(cases):
        source = tmp_path / ("source-%d" % index)
        review = reviewed_transport_case(source, subject=subject, created_at=stamp, task_ref="synthetic-%d" % index)
        curate(source, site, review=review, asset_base="./")
    before = (site / "index.json").read_bytes()
    listing = json.loads(before)
    originals = {row["metadata"]: (site / row["metadata"]).read_bytes() for row in listing["entries"]}
    assert render_static_gallery(site, asset_base="./") == 14
    assert (site / "index.json").read_bytes() == before
    assert all((site / name).read_bytes() == raw for name, raw in originals.items())
    document = GalleryDocument((site / "index.html").read_text())
    assert len(document.histories["family:Dragon"]) == 4
    assert len(document.histories["subject:A dragonfly by a reed"]) == 2
    assert len(document.histories["family:Sunflower"]) == 2
    assert len(document.histories["family:Mountains"]) == 2
    assert len(document.histories["subject:A quiet lake"]) == 2
    assert len(document.histories["subject:A quiet lake at dusk"]) == 2
    by_id = {row["id"]: row for row in listing["entries"]}
    dragon_subjects = [by_id[key]["subject"] for key in document.histories["family:Dragon"]]
    assert dragon_subjects == ["A flying DRAGON", "A flying DRAGON", "A resting dragon", "A resting dragon"]
    assert {row["subject"] for row in listing["entries"]} == {subject for subject, _ in cases}


@contextmanager
def gallery_server(site):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(site)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%d/" % server.server_address[1]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_gallery_poll_grows_synthetic_history_without_resetting_scroll(tmp_path):
    """Synthetic receipt transport only, served locally; no model or deployment."""
    playwright = pytest.importorskip("playwright.sync_api")
    site = tmp_path / "site"
    site.mkdir()
    template = Path(__file__).resolve().parents[2] / "docs" / "bean-draw" / "index.html"
    (site / "index.html").write_text(template.read_text())
    for index, subject in enumerate(("A small dragon", "A sunflower in a pot")):
        source = tmp_path / ("initial-%d" % index)
        review = reviewed_transport_case(source, subject=subject, task_ref="initial-%d" % index)
        curate(source, site, review=review, asset_base="./")
    response_listing = json.loads((site / "index.json").read_text())
    initial_html = (site / "index.html").read_bytes()
    with gallery_server(site) as base, playwright.sync_playwright() as manager:
        try:
            browser = manager.chromium.launch(headless=True, args=["--no-sandbox"])
        except playwright.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("Optional Playwright Chromium binary is not installed")
            raise
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.add_init_script("window.setInterval = function(callback, delay) { window.__pollGallery = callback; window.__pollDelay = delay; return 1; };")
        page.route("**/index.json", lambda route: route.fulfill(json=response_listing))
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base)
        page.wait_for_function("window.__pollDelay === 60000 && !document.getElementById('filter').disabled")
        page.evaluate("window.__pollGallery()")
        page.evaluate("window.__firstCard = document.querySelector('#gallery .card')")
        page.locator('[data-subject="family:Dragon"]').evaluate("row => row.scrollLeft = 120")
        page.locator('[data-subject="family:Sunflower"]').evaluate("row => row.scrollLeft = 90")
        page.evaluate("window.__pollGallery()")
        assert page.evaluate("window.__firstCard === document.querySelector('#gallery .card')")
        for index in range(5):
            source = tmp_path / ("growth-%d" % index)
            review = reviewed_transport_case(source, subject="A small dragon", task_ref="growth-%d" % index,
                                             created_at="2026-12-%02dT12:00:00Z" % (index + 1))
            curate(source, site, review=review, asset_base="./")
        response_listing = json.loads((site / "index.json").read_text())
        new_ids = {row["id"] for row in response_listing["entries"]} - {
            row["id"] for row in json.loads(re.search(
                rb'<script id="gallery-data" type="application/json">(.*?)</script>', initial_html, re.S)[1])["entries"]}
        # The open page has the old four-preview bundle. New images must use
        # actual served assets, with no HTML navigation or fixed card limit.
        page.evaluate("window.__pollGallery()")
        assert page.locator("#gallery .card").count() == 14
        assert page.locator('[data-subject="family:Dragon"]').evaluate("row => row.scrollLeft") == 120
        assert page.locator('[data-subject="family:Sunflower"]').evaluate("row => row.scrollLeft") == 90
        page.wait_for_function("Array.from(document.querySelectorAll('#gallery img')).every(image => image.complete && image.naturalWidth > 0)")
        for identity in new_ids:
            assert page.locator('[data-entry-id="' + identity + '"] img').get_attribute("src").startswith("./entries/")
        assert page.locator("#count").inner_text() == "(14)"
        dates = page.locator('[data-subject="family:Dragon"] time').evaluate_all("times => times.map(time => Date.parse(time.dateTime))")
        assert dates == sorted(dates)
        page.locator("#gallery .card").last.click()
        assert page.locator("#detail-title").inner_text() == "Intended subject: A sunflower in a pot"
        assert page.locator("#receipt").get_attribute("href").startswith("./entries/")
        assert not errors
        browser.close()


@pytest.mark.parametrize("svg", [
    b'<!DOCTYPE svg [<!ENTITY x "expanded">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>',
    b'<?xml-stylesheet href="https://example.org/a.css"?><svg xmlns="http://www.w3.org/2000/svg"/>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><circle xmlns="urn:foreign"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg" width="9999999999"/>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><circle cx="nan"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><rect fill="u\\72l(//example.org/a)"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1e999 1e999"/>',
])
def test_svg_security_before_rasterization(svg):
    with pytest.raises(ValueError):
        validate_svg(svg)


def test_curator_rechecks_existing_assets_and_index(tmp_path):
    source, site = tmp_path / "source", tmp_path / "site"
    make_demo(source)
    curate(source, site)
    listing = json.loads((site / "index.json").read_text())
    (site / listing["entries"][0]["svg"]).write_text("tampered")
    with pytest.raises(ValueError):
        curate(source, site)


def test_duplicate_index_entries_are_rejected(tmp_path):
    source, site = tmp_path / "source", tmp_path / "site"
    make_demo(source)
    curate(source, site)
    index = site / "index.json"
    listing = json.loads(index.read_text())
    listing["entries"].append(listing["entries"][0])
    index.write_text(json.dumps(listing))
    with pytest.raises(ValueError, match="Duplicate"):
        curate(source, site)


def test_fixture_cannot_claim_live_execution(tmp_path):
    source = tmp_path / "source"
    make_demo(source)
    meta = source / "attempt_01.json"
    row = json.loads(meta.read_text())
    row["execution_mode"] = "live_model"
    meta.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="Fixture mislabeled"):
        curate(source, tmp_path / "site")


def reviewed_transport_case(source, *, subject=None, created_at="2026-11-19T00:00:00Z", task_ref=None):
    """Synthetic receipt transport case, never a claim of live model output."""
    from io import BytesIO
    pytest.importorskip("PIL.Image")
    try:
        import cairosvg
    except (ImportError, OSError):
        pytest.skip("Optional CairoSVG preview backend unavailable")
    from bean.creativity.artifacts import rasterize
    from scripts.build_bean_draw_gallery import REVIEW_SCHEMA
    make_demo(source)
    run = {"schema": "bean.draw.run.v1", "run_id": "transport-test", "history": []}
    for meta in source.glob("attempt_[0-9][0-9].json"):
        row = json.loads(meta.read_text())
        row.update(provider_kind="ollama", execution_mode="live_model",
                   source_git_sha="a" * 40, created_at_utc=created_at,
                   subject_source="autonomous", run_id="transport-test",
                   verification_state="artifacts_verified")
        if subject is not None:
            row["subject"] = subject
        if task_ref is not None:
            row["task_ref"] = task_ref
        name = meta.stem + ".png"
        preview = rasterize(source / row["svg_file"], source / name)
        row.update(png_file=name, **preview)
        meta.write_text(json.dumps(row))
        run["history"].append({"attempt": row["attempt"], "metadata_sha256": sha256(meta.read_bytes()).hexdigest(),
                               "sha256": row["svg_sha256"], "png_sha256": row["png_sha256"]})
    (source / "run.json").write_text(json.dumps(run))
    review = source / "public-review.json"
    report = {"schema": REVIEW_SCHEMA, "reviewer": "synthetic-test-only",
              "reviewed_at_utc": "2026-11-19T00:00:00Z", "public_safe": True,
              "files": {p.name: sha256(p.read_bytes()).hexdigest()
                        for p in source.iterdir() if p.is_file()}}
    review.write_text(json.dumps(report))
    return review


def test_public_model_records_require_hash_bound_review(tmp_path):
    source, site = tmp_path / "source", tmp_path / "site"
    review = reviewed_transport_case(source)
    with pytest.raises(ValueError, match="explicit public-safe"):
        curate(source, site)
    report = json.loads(review.read_text())
    report["files"]["attempt_01.svg"] = "0" * 64
    review.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="exact artifact bytes"):
        curate(source, site, review=review)
    assert not (site / "index.json").exists()


def test_reviewed_transport_preserves_exact_receipts_and_png(tmp_path):
    source, site = tmp_path / "source", tmp_path / "site"
    review = reviewed_transport_case(source)
    result = curate(source, site, review=review)
    assert result["added"] == 2
    listing = json.loads((site / "index.json").read_text())
    for entry in listing["entries"]:
        assert entry["origin"] == "live_model_artifact_verified"
        assert entry["independent_visual_verification"] is False
        original = source / ("attempt_%02d.json" % entry["attempt"])
        assert (site / entry["attempt_receipt"]).read_bytes() == original.read_bytes()
        assert sha256((site / entry["png"]).read_bytes()).hexdigest() == entry["png_sha256"]
        assert sha256((site / entry["run_receipt"]).read_bytes()).hexdigest() == entry["run_receipt_sha256"]
    assert curate(source, site, review=review)["added"] == 0
    (site / listing["entries"][0]["png"]).unlink()
    with pytest.raises(ValueError):
        curate(source, site, review=review)


def test_live_transport_rejects_incomplete_identity(tmp_path):
    source = tmp_path / "source"
    review = reviewed_transport_case(source)
    meta = source / "attempt_01.json"
    row = json.loads(meta.read_text())
    row["source_git_sha"] = "local-unverified"
    meta.write_text(json.dumps(row))
    report = json.loads(review.read_text())
    report["files"][meta.name] = sha256(meta.read_bytes()).hexdigest()
    review.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="incomplete provenance|does not bind"):
        curate(source, tmp_path / "site", review=review)


def test_run_receipt_must_bind_sidecar_and_artifact_hashes(tmp_path):
    source = tmp_path / "source"
    review = reviewed_transport_case(source)
    run_path = source / "run.json"
    run = json.loads(run_path.read_text())
    run["history"][0]["metadata_sha256"] = "f" * 64
    run_path.write_text(json.dumps(run))
    report = json.loads(review.read_text())
    report["files"]["run.json"] = sha256(run_path.read_bytes()).hexdigest()
    review.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="does not bind"):
        curate(source, tmp_path / "site", review=review)


def test_index_paths_cannot_escape_gallery(tmp_path):
    source, site = tmp_path / "source", tmp_path / "site"
    make_demo(source)
    curate(source, site)
    listing = json.loads((site / "index.json").read_text())
    listing["entries"][0]["svg"] = "../private.svg"
    (site / "index.json").write_text(json.dumps(listing))
    with pytest.raises(ValueError, match="Unsafe gallery"):
        curate(source, site)


def test_hashes_alone_cannot_certify_a_fake_preview(tmp_path):
    source = tmp_path / "source"
    review = reviewed_transport_case(source)
    from PIL import Image
    image_path = source / "attempt_01.png"
    Image.new("RGB", (512, 512), "white").save(image_path)
    meta_path = source / "attempt_01.json"
    row = json.loads(meta_path.read_text())
    row["png_sha256"] = sha256(image_path.read_bytes()).hexdigest()
    meta_path.write_text(json.dumps(row))
    run_path = source / "run.json"
    run = json.loads(run_path.read_text())
    entry = next(e for e in run["history"] if e["attempt"] == 1)
    entry.update(png_sha256=row["png_sha256"], metadata_sha256=sha256(meta_path.read_bytes()).hexdigest())
    run_path.write_text(json.dumps(run))
    report = json.loads(review.read_text())
    report["files"].update({p.name: sha256(p.read_bytes()).hexdigest()
                             for p in (image_path, meta_path, run_path)})
    review.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="does not depict"):
        curate(source, tmp_path / "site", review=review)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_alternate_xml_encoding_cannot_bypass_entity_rejection(encoding):
    source = ('<?xml version="1.0" encoding="UTF-16"?>'
              '<!DOCTYPE svg [<!ENTITY size "256">]>'
              '<svg xmlns="http://www.w3.org/2000/svg" width="&size;" height="256"/>')
    with pytest.raises(ValueError):
        validate_svg(source.encode(encoding))
