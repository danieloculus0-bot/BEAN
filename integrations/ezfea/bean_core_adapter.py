"""EZ-FEA ↔ BEAN Core Interface v1: EZ-FEA asks BEAN how to mesh an axial-bar job, runs its own solver, checks
the result independently and tells BEAN what happened.

Needs only EZ-FEA (``ezfea.axial_bar``) and BEAN's stdlib client (``bean.interface.client``, vendorable).
BEAN never runs the solver and never marks its own result correct: the closed-form check does.
"""
from __future__ import annotations

import math

from ezfea.axial_bar import solve

TASK_KIND = "ezfea.axial_bar.tapered"
DESCRIPTION = {"physics": "axial", "element": "linear_2node", "geometry": "linear_taper"}
MESHES = {"coarse": 2, "medium": 8, "fine": 32}
OPTIONS = {"coarse": 0.5, "medium": 1.0, "fine": 4.0, "ask": 3.0}     # cost; "ask" = escalate to an engineer
STAKES = {"success": 10.0, "failure": -50.0}
TOLERANCE = {"loose": 0.01, "tight": 0.001}


def taper_class(ratio):
    return "none" if ratio < 1.05 else "mild" if ratio < 2 else "strong" if ratio < 8 else "severe"


def situation(job):
    return {"taper": taper_class(job["area_ratio"]), "tolerance": job["tolerance"]}


def solve_tip_displacement(job, elements):
    """EZ-FEA's actual 1D solver: piecewise-constant area at each element's midpoint."""
    a1 = job["area_root_m2"]
    a2 = a1 / job["area_ratio"]
    length = job["length_m"]
    els = [{"length_m": length / elements, "area_m2": a1 + (a2 - a1) * (i + 0.5) / elements,
            "youngs_modulus_pa": job["modulus_pa"]} for i in range(elements)]
    forces = [0.0] * (elements + 1)
    forces[-1] = job["force_n"]
    out = solve({"elements": els, "nodal_forces_n": forces, "prescribed_displacements_m": {"0": 0.0}})
    return out["displacements_m"][-1], out["force_balance_residual_n"]


def closed_form_tip_displacement(job):
    """Independent check: exact tip displacement of a linearly tapered bar under an end load."""
    a1 = job["area_root_m2"]
    a2 = a1 / job["area_ratio"]
    e, f, length = job["modulus_pa"], job["force_n"], job["length_m"]
    if abs(a1 - a2) < 1e-15 * a1:
        return f * length / (e * a1)
    return f * length * math.log(a1 / a2) / (e * (a1 - a2))


def passes(job, mesh):
    tip, residual = solve_tip_displacement(job, MESHES[mesh])
    exact = closed_form_tip_displacement(job)
    error = abs(tip - exact) / abs(exact)
    return error <= TOLERANCE[job["tolerance"]], error, residual


def run_job(bean, job, *, explore=True):
    """One EZ-FEA job through BEAN: ASK → solve → independent check → TELL. Returns a record."""
    d = bean.ask(task_kind=TASK_KIND, situation=situation(job), options=OPTIONS, stakes=STAKES,
                 description=DESCRIPTION, explore=explore, request_ref=job["job_id"])
    method = d["choice"]["method"]
    rec = {"job_id": job["job_id"], "decision_id": d["decision_id"], "method": method,
           "situation": situation(job), "p_success": d["choice"].get("p_success"),
           "needs": [n["kind"] for n in d["needs"]], "investigations": len(d["investigations"]),
           "learning_opportunities": [x["kind"] for x in d["learning_opportunities"]]}
    if method == "ask":
        # The engineer analyses the job (exact answer) and grades each mesh against it.
        grades = {m: passes(job, m)[0] for m in MESHES}
        t = bean.tell(decision_id=d["decision_id"], success=None, shadow=grades, source="closed_form_check",
                      evidence_refs=[f"job:{job['job_id']}"])
        rec.update(correct=True, value=-OPTIONS["ask"], shadow=grades)
    else:
        ok, error, residual = passes(job, method)
        t = bean.tell(decision_id=d["decision_id"], success=ok, source="closed_form_check",
                      evidence_refs=[f"job:{job['job_id']}", f"rel_error:{error:.3e}", f"residual_n:{residual:.3e}"])
        rec.update(correct=ok, rel_error=error,
                   value=(STAKES["success"] if ok else STAKES["failure"]) - OPTIONS[method])
    learning = t.get("learning", {})
    rec["belief_before"] = learning.get("belief_before")
    rec["belief_after"] = learning.get("belief_after")
    rec["digest_after"] = learning.get("selector_digest_after")
    return rec
