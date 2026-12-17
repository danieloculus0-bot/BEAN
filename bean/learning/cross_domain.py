"""Cross-domain investigation across AXIOM modules, Morale first (QCDSM).

When Quality, Cost, Delivery or Safety deteriorates, AXIOM's founding rule is to
investigate the human operating conditions first. This module tests a graph
of candidate relationships between department-level series, for example

    overtime per head -> absence rate -> capacity shortfall -> late operations
    overtime per head -> defect rate  -> job cost

Each edge is a hypothesis. It is tested by lagged correlation over periods
with a Fisher-z 95% interval and reported as *association*, never as cause.
Candidate edges can come from the default graph or from LLM discovery; the
arithmetic is the same.

Money is never counted twice: a job's loss is attributed once to the cost line
where it occurred (overtime premium, scrap, labor). Chains explain a line, they
do not add to it.
"""
from __future__ import annotations

import hashlib
import json
import math
from statistics import mean

SCHEMA = "bean.qcdsm.cross_domain_investigation.v1"
MORALE = ("overtime_per_head", "absence_rate", "exhausted_pto_rate", "turnover_rate")
DEFAULT_EDGES = (
    ("overtime_per_head", "absence_rate", "+"),
    ("overtime_per_head", "defect_rate", "+"),
    ("absence_rate", "capacity_shortfall_rate", "+"),
    ("capacity_shortfall_rate", "late_rate", "+"),
    ("absence_rate", "late_rate", "+"),
    ("defect_rate", "cost_overrun_rate", "+"),
    ("material_shortage_rate", "late_rate", "+"),
)


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = mean(xs), mean(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def _edge(series: dict, driver: str, outcome: str, sign: str, max_lag: int) -> dict:
    a = {p["period_end"]: p["value"] for p in series.get(driver, [])}
    b = {p["period_end"]: p["value"] for p in series.get(outcome, [])}
    periods = sorted(set(a) | set(b))
    best = None
    for lag in range(max_lag + 1):
        pairs = [(a[periods[i]], b[periods[i + lag]]) for i in range(len(periods) - lag)
                 if periods[i] in a and periods[i + lag] in b]
        r = _pearson([x for x, _ in pairs], [y for _, y in pairs])
        if r is None or len(pairs) < 6:
            continue
        z = math.atanh(max(min(r, 0.999999), -0.999999))
        half = 1.96 / math.sqrt(len(pairs) - 3)
        lo, hi = math.tanh(z - half), math.tanh(z + half)
        supported = lo > 0 if sign == "+" else hi < 0
        cand = {"driver": driver, "outcome": outcome, "expected_sign": sign, "lag_periods": lag, "n": len(pairs),
                "r": round(r, 4), "interval_95": [round(lo, 4), round(hi, 4)], "associated": supported}
        if best is None or (cand["associated"], abs(r)) > (best["associated"], abs(best["r"])):
            best = cand
    return best or {"driver": driver, "outcome": outcome, "expected_sign": sign, "associated": False,
                    "n": 0, "reason": "fewer than 6 paired periods"}


def investigate(department: str, series: dict, *, deteriorated: str, edges=DEFAULT_EDGES, max_lag: int = 1,
                job_variance: list[dict] | None = None) -> dict:
    """Morale-first investigation of why ``deteriorated`` got worse in ``department``."""
    tested = [_edge(series, d, o, s, max_lag) for d, o, s in edges if d in series and o in series]
    found = {(e["driver"], e["outcome"]): e for e in tested if e["associated"]}

    def paths(node, seen):
        ins = [e for (d, o), e in found.items() if o == node and d not in seen]
        if not ins:
            return [[node]]
        out = []
        for e in ins:
            for p in paths(e["driver"], seen | {node}):
                out.append(p + [node])
        return out

    chains = [p for p in paths(deteriorated, set()) if len(p) > 1]
    morale_chains = [c for c in chains if c[0] in MORALE]
    other_chains = [c for c in chains if c[0] not in MORALE]
    checked_morale = [e for e in tested if e["driver"] in MORALE]
    if morale_chains:
        first = ("Morale first: the deterioration is associated with workforce conditions upstream "
                 f"({' -> '.join(morale_chains[0])}). Test a voluntary, measured improvement to those conditions before "
                 "isolated QCDS fixes; containment and safety actions are not delayed.")
    elif checked_morale:
        first = ("Morale checked first: no association with workforce conditions in this data. Address the actual cause"
                 + (f" ({' -> '.join(other_chains[0])})." if other_chains else "; no tested driver explains it."))
    else:
        first = "Morale could not be checked: no workforce series for this department. The evidence gap is reported, not filled."
    attribution = None
    if job_variance is not None:
        lines = [{"line": v["line"], "variance": v["variance"],
                  "possible_upstream": ([" -> ".join(c) for c in morale_chains + other_chains
                                         if c[-1] in _LINE_OUTCOMES.get(_line_kind(v["line"]), ())] or None)}
                 for v in job_variance]
        attribution = {"lines": lines, "attributed_total": round(sum(v["variance"] for v in job_variance), 2),
                       "rule": "each dollar is attributed once to the line where it occurred; chains explain, never add"}
    result = {"schema": SCHEMA, "department": department, "deteriorated": deteriorated, "edges_tested": tested,
              "chains": [{"path": c, "morale_rooted": c[0] in MORALE,
                          "links": [found[(c[i], c[i + 1])] for i in range(len(c) - 1)]} for c in morale_chains + other_chains],
              "conclusion": first, "evidence_kind": "association across periods; not proof of cause",
              "loss_attribution": attribution}
    result["investigation_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()
    return result


_LINE_OUTCOMES = {"overtime": ("capacity_shortfall_rate", "late_rate", "absence_rate"),
                  "scrap": ("defect_rate", "cost_overrun_rate"), "labor": ("cost_overrun_rate",)}


def _line_kind(name: str) -> str:
    low = name.lower()
    return "overtime" if "overtime" in low else "scrap" if "scrap" in low else "labor" if low.startswith("op") else "other"
