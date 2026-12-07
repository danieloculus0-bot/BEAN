#!/usr/bin/env python3
"""Check the actually served gallery, original bytes and browser image loading.

This verifies publication and display, never artistic quality or learning.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.build_bean_draw_gallery import validate_index

DEFAULT_URL = "https://danieloculus0-bot.github.io/BEAN/bean-draw/"
ASSET = re.compile(r"entries/[a-f0-9]{20}\.(?:svg|png|json|attempt\.json|run\.json|review\.json)")


def read_url(url, limit=20_000_000):
    with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=30) as response:
        if response.status != 200:
            raise ValueError("Gallery request did not return HTTP 200")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversized gallery response")
        return data


def artifact_paths(index):
    if index.get("schema") != "bean.draw.gallery.v1" or not isinstance(index.get("entries"), list):
        raise ValueError("Unsupported gallery index")
    paths = set()
    for entry in index["entries"]:
        for key in ("svg", "png", "metadata", "attempt_receipt", "run_receipt", "public_review"):
            name = entry.get(key)
            if name is not None:
                if not isinstance(name, str) or not ASSET.fullmatch(name):
                    raise ValueError("Unsafe gallery artifact path")
                paths.add(name)
    return sorted(paths)


def browser_check(url, index, screenshot=None):
    from playwright.sync_api import sync_playwright
    live = [e for e in index["entries"] if e["origin"] == "live_model_artifact_verified"]
    fixtures = [e for e in index["entries"] if e["origin"] == "synthetic_fixture"]
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.on("pageerror", lambda error: errors.append(str(error)))
            response = page.goto(url, wait_until="networkidle", timeout=45_000)
            assert response is not None and response.status == 200
            page.wait_for_function("""() => {
                const images = [...document.querySelectorAll('#gallery .card img')];
                return images.length > 0 && images.every(i => i.complete && i.naturalWidth > 0);
            }""")
            assert page.locator("#gallery .card").count() == len(live), "Wrong live drawing count"
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(0, 0, 0)"
            assert page.locator(".history-track").count() > 0, "Missing scrollable histories"
            ids = page.locator("#gallery .card").evaluate_all("cards => cards.map(c => c.dataset.entryId)")
            assert set(ids) == {e["id"] for e in live}, "Fixtures or missing live records in default view"
            for width in (1280, 390):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Page overflows"
                if width == 390 and len(live) > page.locator(".history-track").count():
                    assert page.locator(".history-track").evaluate_all(
                        "rows => rows.some(r => r.scrollWidth > r.clientWidth)"), "History cannot scroll"
            page.select_option("#filter", "synthetic_fixture")
            assert page.locator("#gallery .card").count() == len(fixtures), "Fixture view mismatch"
            if fixtures:
                assert "SYNTHETIC TEST FIXTURE" in page.locator("#gallery").inner_text()
            page.select_option("#filter", "live_model_artifact_verified")
            assert page.locator("#gallery .card").count() == len(live)
            if screenshot:
                page.screenshot(path=str(screenshot), full_page=True)
            assert not errors, errors
            return {"live_images_decoded": len(live), "separate_fixtures": len(fixtures),
                    "black_background": True, "scrollable_histories": True,
                    "mobile_width": 390, "javascript_errors": errors}
        finally:
            browser.close()


def check_gallery(url=DEFAULT_URL, *, source=None, browser=True, screenshot=None):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("An HTTP(S) gallery URL without credentials is required")
    url = url.rstrip("/") + "/"
    html = read_url(url + "index.html")
    raw_index = read_url(url + "index.json")
    index = json.loads(raw_index)
    paths = artifact_paths(index)
    live = sum(e.get("origin") == "live_model_artifact_verified" for e in index["entries"])
    if not live:
        raise ValueError("The public gallery contains zero genuine drawings")
    if source:
        source = Path(source)
        for name, raw in (("index.html", html), ("index.json", raw_index)):
            if raw != (source / name).read_bytes():
                raise ValueError("The public release differs from source: " + name)
    with tempfile.TemporaryDirectory(prefix="bean-gallery-sweep-") as temporary:
        folder = Path(temporary)
        def fetch(name):
            raw = read_url(urljoin(url, name), limit=5_000_000)
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            if source and raw != (source / name).read_bytes():
                raise ValueError("Published artifact differs from source: " + name)
            return name
        with ThreadPoolExecutor(max_workers=6) as pool:
            downloaded = list(pool.map(fetch, paths))
        validate_index(folder, index)
    result = {"schema": "bean.draw.gallery_sweep.v1", "state": "passed",
              "observed_at_utc": datetime.now(timezone.utc).isoformat(), "url": url,
              "live_drawings": live, "artifact_files_checked": len(downloaded),
              "html_sha256": sha256(html).hexdigest(), "index_sha256": sha256(raw_index).hexdigest(),
              "source_bytes_matched": source is not None,
              "artistic_quality_verified": False, "learning_improvement_verified": False}
    if browser:
        result["browser"] = browser_check(url, index, screenshot)
    else:
        result["browser"] = {"state": "not_requested"}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--source", type=Path, help="Require exact served bytes to match this gallery directory")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--http-only", action="store_true", help="Explicitly omit browser evidence")
    args = parser.parse_args()
    try:
        result = check_gallery(args.url, source=args.source, browser=not args.http_only,
                               screenshot=args.screenshot)
        status = 0
    except Exception as exc:
        result = {"schema": "bean.draw.gallery_sweep.v1", "state": "failed",
                  "observed_at_utc": datetime.now(timezone.utc).isoformat(),
                  "url": args.url, "error": type(exc).__name__ + ": " + str(exc)[:500]}
        status = 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
