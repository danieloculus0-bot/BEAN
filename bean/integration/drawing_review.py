"""Reconcile a drawing's requirements against what an extractor found, without inventing anything.

Two independent readings of the same PDF are compared:

1. the extractor's characteristics (EZ-FAIR ``extract_candidates`` receipt), and
2. BEAN's own text pass (``pypdf``, a different library from EZ-FAIR's pdfplumber path).

Every requirement BEAN keeps is traceable to the exact source line, page and PDF hash.
Nothing is filled in: a tap note with no thread designation is reported as missing
information, never completed from a "typical" size. A requirement the extractor dropped,
a thread measured with the wrong instrument, a range note parsed as two toleranced
dimensions, and a title block that disagrees with the purchase order are reported as
discrepancies for a person to resolve.

The patterns below are human-written abstractions of drafting conventions (thread
designations, note keywords). They are listed in ``ABSTRACTIONS`` so reports can say so.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

ABSTRACTIONS = (
    "Unified/metric thread designation grammar (THREAD_RE)",
    "requirement note keywords: TAP, THREAD, FINISH, MATERIAL, HEAT TREAT, PLATE, ANODIZE",
    "title-block fields: PART NO, REV",
    "dimension-role assignment by magnitude in plate_geometry (confirm on drawing)",
    "drilled-hole note grammar (HOLE_RE) and external-reference notes (REFERENCE_RE)",
)

THREAD_RE = re.compile(
    r"(?P<count>\d+)X\s+(?P<size>#?\d+(?:/\d+)?)-(?P<tpi>\d+)\s+(?P<series>UN[CFJ]?)(?:-(?P<cls>\d[AB]))?"
    r"|(?P<mcount>\d+)X\s+(?P<metric>M\d+(?:\.\d+)?(?:\s*[Xx]\s*\d+(?:\.\d+)?)?)(?:-(?P<mcls>\d[gGhH]))?")
# A thread designation on its own, with or without a count ("1/4-20 UNC-2B", "M6x1.0-6H").
DESIGNATION_RE = re.compile(r"#?\d+(?:/\d+)?-\d+\s*UN[CFJ]?(?:-\d[AB])?|\bM\d+(?:\.\d+)?(?:\s*[Xx]\s*\d+(?:\.\d+)?)?(?:-\d[gGhH])?")
HOLE_RE = re.compile(r"(?P<count>\d+)X\s+Ø\s*(?P<dia>\d*\.\d+)\s+THRU(?:\s+ON\s+Ø\s*(?P<bc>\d*\.\d+)\s+B\.?C\.?)?")
# A note that defines something by pointing at another document ("PER CAD MODEL", "PER SYN-STD-12").
REFERENCE_RE = re.compile(r"\bPER\s+(?P<ref>CAD MODEL|3D MODEL|MODEL|[A-Z]{2,}(?:-[A-Z0-9]+)*-\d[\w-]*)")
# Lines that are dimensions or title-block boilerplate rather than requirements notes.
DIMENSION_LINE_RE = re.compile(r"Ø?\s*\d*\.\d+(\s*±\s*\d*\.\d+)?")
TITLE_BLOCK_PREFIXES = ("PART NO", "TITLE:", "UNLESS OTHERWISE", "SYNTHETIC FIXTURE", "REF ", "DRAWN", "CHECKED",
                        "SCALE", "SHEET")
TAP_WORD = re.compile(r"\b(TAP|TAPPED|THREAD|THD)\b")
COUNT_RE = re.compile(r"\b(\d+)X\b")
RANGE_RE = re.compile(r"(\d*\.\d+)\s*-\s*(\d*\.\d+)")
SPEC_RE = re.compile(r"\b(PER|SPEC|SPECIFICATION)\b")

# Tap drills come from a published table, keyed by the designation on the drawing only.
TAP_DRILL_IN = {("1/4", "20", "UNC"): 0.201, ("#10", "24", "UNC"): 0.1495, ("#10", "32", "UNF"): 0.159,
                ("5/16", "18", "UNC"): 0.257, ("3/8", "16", "UNC"): 0.3125, ("#8", "32", "UNC"): 0.136}


def thread_geometry(size: str, tpi: str | None = None) -> dict | None:
    """Major diameter and pitch (mm) from a Unified designation as written on the drawing.

    Fractions ("1/4"), numbered sizes ("#10": 0.060 + 0.013 x N inch) and decimal inch sizes are
    converted; anything else returns None (the caller must not guess).
    """
    if not tpi:
        return None
    size = size.strip()
    try:
        if size.startswith("#"):
            major_in = 0.060 + 0.013 * int(size[1:])
        elif "/" in size:
            num, den = size.split("/")
            major_in = int(num) / int(den)
        else:
            major_in = float(size)
        return {"major_diameter_mm": round(major_in * 25.4, 6), "pitch_mm": round(25.4 / int(tpi), 6)}
    except (ValueError, ZeroDivisionError):
        return None


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class Requirement:
    req_id: str
    kind: str                 # thread | finish | material | dimension | title
    text: str
    page: int
    status: str = "complete"  # complete | missing_information
    details: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)


def text_lines(pdf: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader
    out = []
    for page_no, page in enumerate(PdfReader(str(pdf)).pages, start=1):
        for line in (page.extract_text() or "").splitlines():
            if line.strip():
                out.append((page_no, " ".join(line.split())))
    return out


def _requirements(lines, package_documents=None) -> tuple[list[Requirement], dict]:
    present = {str(d).upper() for d in (package_documents or ())}
    reqs, title = [], {}
    n = 0

    def add(**kw):
        nonlocal n
        n += 1
        reqs.append(Requirement(req_id=f"REQ-{n:02d}", **kw))
        return reqs[-1]

    for page, line in lines:
        upper = line.upper()
        if m := re.search(r"PART NO:\s*(\S+)", upper):
            title["part_number"] = m.group(1)
        if m := re.search(r"\bREV:\s*(\S+)", upper):
            title["revision"] = m.group(1)
        ref = REFERENCE_RE.search(upper)
        if ref and not TAP_WORD.search(upper):
            if ref.group("ref") in present:
                add(kind="reference", text=line, page=page, details={"reference": ref.group("ref"),
                                                                     "reference_in_package": True})
            else:
                add(kind="reference", text=line, page=page, status="missing_information",
                    details={"reference": ref.group("ref"), "reference_in_package": False},
                    missing=[f"referenced document '{ref.group('ref')}' is not in the package"])
            continue
        if (h := HOLE_RE.search(upper)) and not TAP_WORD.search(upper):
            add(kind="hole", text=line, page=page,
                details={"count": int(h.group("count")), "diameter_in": float(h.group("dia")),
                         "bolt_circle_in": float(h.group("bc")) if h.group("bc") else None})
            continue
        if TAP_WORD.search(upper) or THREAD_RE.search(upper):
            t = THREAD_RE.search(upper)
            count = COUNT_RE.search(upper)
            r = add(kind="thread", text=line, page=page,
                    details={"count": int(count.group(1)) if count else None, "thru": "THRU" in upper})
            if t and t.group("size"):
                r.details.update(size=t.group("size"), tpi=t.group("tpi"), series=t.group("series"),
                                 thread_class=t.group("cls"), system="inch")
                if not t.group("cls"):
                    r.status, r.missing = "missing_information", ["thread class"]
            elif t and t.group("metric"):
                r.details.update(size=t.group("metric"), thread_class=t.group("mcls"), system="metric")
                if not t.group("mcls"):
                    r.status, r.missing = "missing_information", ["thread tolerance class"]
            else:
                r.status, r.missing = "missing_information", ["thread size", "thread pitch/series", "thread class"]
            if ref:
                r.details["reference"] = ref.group("ref")
                r.details["reference_in_package"] = ref.group("ref") in present
            if not r.details["thru"] and "DEEP" not in upper and "↧" not in line:
                r.status = "missing_information"
                r.missing.append("thread depth")
        elif upper.startswith("FINISH"):
            body = upper.split(":", 1)[-1].strip()
            r = add(kind="finish", text=line, page=page, details={"note": body})
            if not body:
                r.status, r.missing = "missing_information", ["finish requirement"]
            elif SPEC_RE.search(body) and not re.search(r"[A-Z]{2,}[- ]?\d", body):
                r.status, r.missing = "missing_information", ["finish specification reference"]
            elif rng := RANGE_RE.search(body):
                r.details["range"] = [float(rng.group(1)), float(rng.group(2))]
        elif upper.startswith("MATERIAL"):
            body = upper.split(":", 1)[-1].strip()
            thk = re.search(r"(\d*\.\d+)\s*THK", body)
            r = add(kind="material", text=line, page=page,
                    details={"material": body.split(" ")[0] if body else None,
                             "thickness_in": float(thk.group(1)) if thk else None})
            if not thk:
                r.status, r.missing = "missing_information", ["material thickness"]
        elif not (DIMENSION_LINE_RE.fullmatch(upper) or any(upper.startswith(k) for k in TITLE_BLOCK_PREFIXES)):
            # A line no grammar here understands is kept for a person to read, never silently dropped.
            add(kind="unrecognized_note", text=line, page=page, status="needs_review",
                missing=["note not understood by BEAN's drawing grammars; a person must confirm its effect"])
    return reqs, title


def review(pdf_path: str, extraction: dict, purchase_order: dict, package_documents=None) -> dict:
    """Return traceable requirements, discrepancies and missing information for one drawing."""
    pdf = Path(pdf_path)
    digest = _sha(pdf)
    if extraction.get("source_sha256") not in (None, digest):
        raise ValueError("extraction receipt is for a different PDF")
    lines = text_lines(pdf)
    reqs, title = _requirements(lines, package_documents)
    chars = extraction.get("characteristics", [])
    discrepancies = []

    def covering(text: str) -> list[dict]:
        key = " ".join(text.split()).upper()
        return [c for c in chars if " ".join(str(c.get("metadata", {}).get("source", "")).split()).upper() == key]

    for r in reqs:
        found = covering(r.text)
        r.details["extractor_characteristics"] = [c.get("char_number") for c in found]
        if r.kind == "thread":
            if not found:
                discrepancies.append({"kind": "unextracted_requirement", "req_id": r.req_id, "text": r.text,
                                      "explanation": "The extractor produced no characteristic for this note, so it "
                                                     "would be missing from the inspection plan."})
            for c in found:
                if str(c.get("tooling", "")).upper() not in ("THREAD GAGE", "THREAD GAUGE", "GO/NO-GO"):
                    discrepancies.append({"kind": "inspection_method", "req_id": r.req_id, "char": c.get("char_number"),
                                          "text": r.text, "extractor": {"tooling": c.get("tooling"),
                                                                         "nominal": c.get("nominal")},
                                          "explanation": "A thread is verified with a GO/NO-GO thread gauge; the "
                                                         f"extractor proposed {c.get('tooling')} on the fraction "
                                                         f"'{c.get('raw_text')}'."})
        if r.kind == "finish" and "range" in r.details and len(found) > 1:
            discrepancies.append({"kind": "range_parsed_as_tolerances", "req_id": r.req_id, "text": r.text,
                                  "chars": [c.get("char_number") for c in found],
                                  "explanation": f"The note gives one range {r.details['range']}; the extractor made "
                                                 f"{len(found)} separate toleranced dimensions from it."})
    # dimensions: kept as the extractor read them, each traced to its source text
    notes = [r for r in reqs if r.kind != "dimension"]   # identical dimension texts are separate dimensions
    for c in chars:
        src = str(c.get("metadata", {}).get("source", ""))
        if any(" ".join(src.split()).upper() == " ".join(r.text.split()).upper() for r in notes):
            continue
        reqs.append(Requirement(req_id=f"REQ-{len(reqs) + 1:02d}", kind="dimension", text=src, page=1,
                                details={"nominal_in": c.get("nominal"), "lsl": c.get("lsl"), "usl": c.get("usl"),
                                         "extractor_characteristics": [c.get("char_number")],
                                         "tolerance_status": c.get("metadata", {}).get("tolerance_status")}))
    for key in ("part_number", "revision"):
        if key in purchase_order and title.get(key) != purchase_order[key]:
            discrepancies.append({"kind": "po_drawing_mismatch", "field": key, "purchase_order": purchase_order[key],
                                  "drawing": title.get(key),
                                  "explanation": f"The purchase order and the drawing title block disagree on {key}."})
    missing = [{"req_id": r.req_id, "text": r.text, "missing": r.missing} for r in reqs if r.status != "complete"]
    for d in discrepancies:
        if d["kind"] == "po_drawing_mismatch":
            missing.append({"req_id": f"PO-{d['field'].upper()}", "text": f"PO {d['field']} {d['purchase_order']} vs "
                            f"drawing {d['drawing']}", "missing": [f"which {d['field']} governs this order"]})
    blocking = [d for d in discrepancies if d["kind"] in ("po_drawing_mismatch",)]
    return {"schema": "bean.drawing_review.v1", "pdf_sha256": digest, "title_block": title,
            "requirements": [r.__dict__ for r in reqs], "discrepancies": discrepancies,
            "missing_information": missing,
            "clarification_required": bool(missing or blocking),
            "abstractions": list(ABSTRACTIONS),
            "extractor": {"candidate_count": extraction.get("candidate_count"),
                          "limitations": extraction.get("limitations")}}


def plate_geometry(reviewed: dict) -> dict:
    """Derive a drilled-and-tapped plate from reviewed requirements, or say exactly what blocks it.

    Dimension roles are assigned by magnitude (two largest: outline; next two: hole pattern).
    That is a stated assumption a person confirms, not a reading of the drawing's geometry.
    """
    reqs = reviewed["requirements"]
    dims = sorted((r["details"]["nominal_in"] for r in reqs if r["kind"] == "dimension"
                   and (r["details"].get("nominal_in") or 0) >= 0.5), reverse=True)
    material = next((r for r in reqs if r["kind"] == "material"), None)
    threads = [r for r in reqs if r["kind"] == "thread"]
    drilled = [r for r in reqs if r["kind"] == "hole"]
    blocked = [f"{r['req_id']}: {', '.join(r['missing'])}" for r in reqs
               if r["status"] != "complete" and r["kind"] not in ("thread",)]
    if len(threads) + len(drilled) > 1:
        blocked.append("more than one hole pattern; only a single 4-hole rectangular pattern is supported")
    if len(dims) < 2:
        blocked.append("need outline dimensions")
    if not material or not material["details"].get("thickness_in"):
        blocked.append("material thickness")
    holes = None
    for t in threads:
        if t["status"] != "complete":
            blocked.append(f"{t['req_id']}: {', '.join(t['missing'])}")
            continue
        d = t["details"]
        drill = TAP_DRILL_IN.get((d["size"], d["tpi"], d["series"]))
        if drill is None:
            blocked.append(f"{t['req_id']}: no tap-drill entry for {d['size']}-{d['tpi']} {d['series']}")
            continue
        holes = {"count": d["count"], "tap_drill_in": drill, "drill_in": drill,
                 "thread": f"{d['size']}-{d['tpi']} {d['series']}-{d['thread_class']}", "req_id": t["req_id"],
                 "thread_geometry": thread_geometry(d["size"], d["tpi"])}
    for r in drilled:
        d = r["details"]
        holes = {"count": d["count"], "tap_drill_in": None, "drill_in": d["diameter_in"], "thread": None,
                 "req_id": r["req_id"]}
    if blocked:
        return {"status": "blocked", "blocked_by": blocked}
    if holes and len(dims) < 4:
        return {"status": "blocked", "blocked_by": ["hole pattern location dimensions not found"]}
    w, h = dims[:2]
    px, py = dims[2:4] if holes else (None, None)
    thk = material["details"]["thickness_in"]
    mm = 25.4
    model = {"version": 1, "units": "mm", "features": [
        {"id": "outline", "type": "sketch", "kind": "rectangle", "plane": "XY", "x": 0, "y": 0, "w": w * mm, "h": h * mm},
        {"id": "plate", "type": "extrude", "sketch": "outline", "distance": thk * mm}]}
    if holes and holes["count"] == 4:
        for i, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            model["features"].append({"id": f"tapdrill{i + 1}", "type": "hole", "plane": "XY", "x": sx * px * mm / 2,
                                      "y": sy * py * mm / 2, "offset": thk * mm, "diameter": holes["drill_in"] * mm,
                                      "depth": thk * mm})
    elif holes:
        return {"status": "blocked", "blocked_by": [f"{holes['req_id']}: {holes['count']} holes; only a 4-hole "
                                                    "rectangular pattern is supported"]}
    import math
    volume = (w * h * thk - (4 * math.pi * (holes["drill_in"] / 2) ** 2 * thk if holes else 0)) * mm ** 3
    return {"status": "ready", "model": model, "holes": holes,
            "independent_reference": {"volume_mm3": volume, "bounds_mm": [w * mm, h * mm, thk * mm],
                                      "method": "closed-form prism minus cylinders"},
            "assumptions": [f"outline {w} x {h} in" + (f" and hole pattern {px} x {py} in" if holes else "")
                            + " assigned by magnitude"],
            "perimeter_mm": 2 * (w + h) * mm}
