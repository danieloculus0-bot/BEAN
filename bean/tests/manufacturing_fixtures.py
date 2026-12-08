"""Synthetic, public-safe fixtures for the manufacturing acceptance tests.

Everything here is invented: "Example Fabrication Co.", part SYN-PLATE-001, machines
LZR-1/DRL-1/... and all rates. Drawings are generated with reportlab so the PDF is a
real file the extractor must read, not a pre-parsed record.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

PO = {"po_number": "PO-SYN-4471", "part_number": "SYN-PLATE-001", "revision": "A", "quantity": 25,
      "required_date": "2027-01-15", "customer": "Example Customer (synthetic)"}

TAP_NOTES = {"A": "4X 1/4-20 UNC-2B THRU",   # complete
             "B": "4X TAP THRU"}             # incomplete: no size, pitch or class

RATES = {"material_each": "6.40", "margin_percent": 25, "laser_per_mm": "0.004", "laser_setup": 45,
         "drill_min_per_hole": "0.6", "tap_min_per_hole": "0.8", "machining_per_min": "1.35", "machining_setup": 60,
         "inspect_min_each": "2", "inspection_per_min": "1.10"}

# Invented starting values for the synthetic site; a real site supplies its own.
CUTTING_DATA = {"drill": {"point_angle_deg": 118, "surface_m_min": 80, "feed_mm_rev": 0.12, "breakthrough_mm": 1.0,
                          "clearance_mm": 5.0},
                "tap": {"surface_m_min": 12, "lead_mm": 3.81}}

WORK_CENTERS = {"laser": ["LZR-1"], "drill": ["DRL-1", "DRL-2"], "tap": ["TAP-1", "TAP-2"]}


def drawing(path: Path, tap_note: str, *, revision: str = "A", extra_notes=()) -> Path:
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=landscape(letter))
    c.setFont("Helvetica", 10)
    c.rect(150, 200, 400, 300)
    for x, y in ((200, 250), (500, 250), (200, 450), (500, 450)):
        c.circle(x, y, 8)
    c.drawString(300, 520, "4.000 ±.010")
    c.drawString(570, 350, "3.000 ±.010")
    c.drawString(160, 180, "3.000 ±.005")
    c.drawString(110, 350, "2.000 ±.005")
    c.drawString(520, 470, tap_note)
    for i, note in enumerate(extra_notes):
        c.drawString(60, 150 + 14 * i, note)
    c.drawString(60, 120, "MATERIAL: 6061-T6 ALUMINUM .250 THK")
    c.drawString(60, 105, "FINISH: BREAK ALL EDGES .010-.020")
    c.rect(560, 30, 220, 80)
    c.drawString(570, 95, f"PART NO: SYN-PLATE-001  REV: {revision}")
    c.drawString(570, 80, "TITLE: MOUNTING PLATE")
    c.drawString(570, 65, "UNLESS OTHERWISE SPECIFIED: .XXX ±.005")
    c.drawString(570, 50, "SYNTHETIC FIXTURE - NOT A CUSTOMER DRAWING")
    c.save()
    return path


def pm_site(folder: Path, *, tap_machines_verified: bool = True) -> Path:
    """A PM Tracker data folder built with PM Tracker's own code.

    LZR-1 verified; DRL-1 has only a seeded 'Last Completed' (baseline); DRL-2 verified;
    TAP-1's last PM failed; TAP-2 verified (or baseline-only when tap_machines_verified=False).
    """
    import pm_capabilities
    from openpyxl import Workbook
    folder.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Machines"
    ws.append(["Machine ID", "Machine Name", "Department", "Criticality"])
    for mid in ("LZR-1", "DRL-1", "DRL-2", "TAP-1", "TAP-2"):
        ws.append([mid, f"Synthetic {mid}", "Fabrication", "High"])
    tasks = wb.create_sheet("PM_Tasks")
    tasks.append(["Task ID", "Machine ID", "Task Name", "FrequencyDays", "Last Completed"])
    seeds = {"DRL-1": "2026-11-20", "TAP-2": None if tap_machines_verified else "2026-11-21"}
    for mid in ("LZR-1", "DRL-1", "DRL-2", "TAP-1", "TAP-2"):
        tasks.append([f"T-{mid}", mid, "Monthly PM", 30, seeds.get(mid)])
    log = wb.create_sheet("Completion_Log")
    log.append(["Completion ID", "Machine ID", "Task ID", "Completed By", "Completion Date", "Completion Time",
                "Notes", "Pass/Fail"])
    completions = [("LZR-1", "Tech A", datetime(2026, 11, 25), "Pass"), ("DRL-2", "Tech A", datetime(2026, 11, 27), "Pass"),
                   ("TAP-1", "Tech B", datetime(2026, 11, 26), "Fail")]
    if tap_machines_verified:
        completions.append(("TAP-2", "Tech B", datetime(2026, 11, 28), "Pass"))
    for i, (mid, who, when, verdict) in enumerate(completions, start=1):
        log.append([f"C{i}", mid, f"T-{mid}", who, when, None, "", verdict])
    wb.save(folder / "pm_data.xlsx")
    pm = pm_capabilities.load_app()
    saved = (pm.DB_FILE, pm.EXCEL_FILE)
    pm.DB_FILE, pm.EXCEL_FILE = folder / "pm_app.db", folder / "pm_data.xlsx"
    try:
        pm.init_db()
        con = pm.db()
        for mid, who, when, _ in completions:
            con.execute("INSERT INTO completions (machine_id, task_id, operator_name, completion_notes, completed_at) "
                        "VALUES (?,?,?,?,?)", (mid, f"T-{mid}", who, "", when.isoformat(timespec="seconds")))
        con.execute("INSERT INTO maintenance_requests (request_number, submitted_by, submitted_at, machine_id, priority,"
                    " description, status) VALUES ('MR-1','Op','2026-12-01T07:00:00','TAP-1','High','Clutch slip','Open')")
        con.commit()
        con.close()
    finally:
        pm.DB_FILE, pm.EXCEL_FILE = saved
    return folder


def letterhead():
    from bean.integration.engineering_rfi import approve_letterhead
    return approve_letterhead("LH-SYN-01", "Example Fabrication Co. (synthetic)",
                              ("100 Example Way", "Exampleville"), approved_by="Document control (synthetic)",
                              approval_ref="DC-SYN-0001")
