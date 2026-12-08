"""Deterministic evaluation of an operational intervention trial (AXIOM QCDSM loop).

An LLM may *propose* that, say, a voluntary shared lunch could shorten
engineering turnaround. Whether the evidence supports it, and what it is
worth, is decided here by reproducible arithmetic over source-linked records:

- Difference-in-differences against comparison departments, so a change every
  department saw (season, demand, a site-wide policy) is not credited to the
  intervention.
- A t-based 95% interval from period-to-period variation, a placebo check that
  treats each comparison department as if it had been treated, and a
  baseline-trend check.
- Competing explanations are tested, not just listed: concurrent interventions
  in the treated or comparison departments, staffing-level shifts, and
  diverging baseline trends make a result ``confounded``.
- Too few periods or no comparison department is ``insufficient_evidence``.
- Economics only for ``supported`` metrics, from estimator-supplied unit values;
  never defaulted. Noncash capacity recovered is reported separately.

Standard library only. No learning happens here; this module produces the
evidence BEAN's experience ledger learns from.
"""
from __future__ import annotations

import hashlib
import json
import math
from statistics import mean, variance

SCHEMA = "bean.qcdsm.intervention_evaluation.v1"
EVIDENCE_SCHEMA = "axiom.intervention_evidence.v1"
VERDICTS = ("supported", "no_detectable_effect", "adverse", "confounded", "insufficient_evidence")
_T95 = ((1, 12.706), (2, 4.303), (3, 3.182), (4, 2.776), (5, 2.571), (6, 2.447), (7, 2.365), (8, 2.306),
        (9, 2.262), (10, 2.228), (12, 2.179), (14, 2.145), (16, 2.120), (20, 2.086), (25, 2.060), (30, 2.042),
        (40, 2.021), (60, 2.000), (120, 1.980))


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def t_critical(df: int) -> float:
    """Two-sided 95% Student t, rounded down to the nearest tabulated df (conservative)."""
    if df < 1:
        return math.inf
    for k, t in reversed(_T95):
        if df >= k:
            return t
    return math.inf


def _rates(rows: list[dict], flags: list[str], label: str) -> list[float]:
    out = []
    for r in rows:
        n, d = r.get("numerator"), r.get("denominator")
        if not all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in (n, d)):
            raise ValueError(f"{label}: numerator and denominator must be finite and nonnegative")
        if d == 0:
            flags.append(f"{label} period {r.get('period_end')} has a zero denominator and was excluded")
            continue
        out.append(n / d)
    return out


def _var_of_mean(xs: list[float]) -> float:
    return variance(xs) / len(xs) if len(xs) >= 2 else math.inf


def _slope(xs: list[float]) -> tuple[float, float]:
    """Least-squares slope per period and its standard error."""
    n = len(xs)
    if n < 3:
        return 0.0, math.inf
    mx, my = (n - 1) / 2, mean(xs)
    sxx = sum((i - mx) ** 2 for i in range(n))
    b = sum((i - mx) * (x - my) for i, x in enumerate(xs)) / sxx
    resid = sum((x - (my + b * (i - mx))) ** 2 for i, x in enumerate(xs)) / (n - 2)
    return b, math.sqrt(resid / sxx)


def _metric(metric: dict, *, treated_dept: str, concurrent: list[dict], min_periods: int) -> dict:
    flags: list[str] = []
    tb = _rates(metric["treated"]["baseline"], flags, f"{treated_dept} baseline")
    tf = _rates(metric["treated"]["followup"], flags, f"{treated_dept} follow-up")
    controls = []
    for comp in metric.get("comparisons") or []:
        cb = _rates(comp["baseline"], flags, f"{comp['department']} baseline")
        cf = _rates(comp["followup"], flags, f"{comp['department']} follow-up")
        if len(cb) >= min_periods and len(cf) >= min_periods:
            controls.append({"department": comp["department"], "base": cb, "follow": cf,
                             "den_base": [r["denominator"] for r in comp["baseline"]],
                             "den_follow": [r["denominator"] for r in comp["followup"]]})
        else:
            flags.append(f"comparison {comp['department']} has fewer than {min_periods} periods in a window; excluded")
    result = {"name": metric["name"], "desired_direction": metric["desired_direction"],
              "periods": {"baseline": len(tb), "followup": len(tf)}, "comparison_departments": [c["department"] for c in controls],
              "data_flags": flags, "competing_explanations": []}
    if len(tb) < min_periods or len(tf) < min_periods or not controls:
        reason = (f"needs at least {min_periods} measured periods in each window and one comparison department; "
                  f"have {len(tb)} baseline, {len(tf)} follow-up, {len(controls)} usable comparisons")
        return {**result, "verdict": "insufficient_evidence", "reason": reason}

    d_treated = mean(tf) - mean(tb)
    changes = [mean(c["follow"]) - mean(c["base"]) for c in controls]
    d_control = mean(changes)
    did = d_treated - d_control
    var = _var_of_mean(tb) + _var_of_mean(tf) + sum(_var_of_mean(c["base"]) + _var_of_mean(c["follow"])
                                                     for c in controls) / len(controls) ** 2
    se_analytic = math.sqrt(var)
    placebo = None
    se = se_analytic
    if len(controls) >= 2:
        placebo_effects = [changes[j] - mean(changes[:j] + changes[j + 1:]) for j in range(len(changes))]
        extreme = sum(abs(p) >= abs(did) for p in placebo_effects)
        placebo = {"effects": [round(p, 6) for p in placebo_effects], "as_or_more_extreme": extreme,
                   "rank_p": round((extreme + 1) / (len(controls) + 1), 4),
                   "note": "rank p is coarse with few comparison departments; placebo spread widens the interval instead"}
        if len(controls) >= 3:
            # Departments differ by more than sampling noise; use their observed spread when it is larger.
            se = max(se_analytic, math.sqrt(mean(p * p for p in placebo_effects)))
    t = t_critical(len(tb) + len(tf) - 2)
    ci = [did - t * se, did + t * se]
    good = -1 if metric["desired_direction"] == "decrease" else 1
    beneficial = (ci[1] < 0) if good < 0 else (ci[0] > 0)
    adverse = (ci[0] > 0) if good < 0 else (ci[1] < 0)

    material = []
    explanations = result["competing_explanations"]
    if d_control != 0 and math.copysign(1, d_control) == math.copysign(1, d_treated) and abs(d_control) >= 0.5 * abs(d_treated):
        explanations.append({"explanation": "comparison departments moved the same way over the same windows "
                             "(season, demand or site-wide change)", "naive_change": round(d_treated, 6),
                             "comparison_change": round(d_control, 6), "handled_by": "difference-in-differences"})
    gap_periods = (len(tb) + len(tf)) / 2
    slope_t, se_t = _slope(tb)
    control_slopes = [_slope(c["base"]) for c in controls]
    slope_diff = slope_t - mean(b for b, _ in control_slopes)
    se_diff = math.sqrt(se_t ** 2 + sum(e ** 2 for _, e in control_slopes) / len(control_slopes) ** 2)
    trend_gap = slope_diff * gap_periods
    distinguishable = abs(slope_diff) > t_critical(len(tb) - 2) * se_diff
    if did != 0 and distinguishable and abs(trend_gap) >= 0.5 * abs(did) and (beneficial or adverse):
        material.append("treated department's baseline was already trending differently from comparisons "
                        f"(projected gap {trend_gap:.4f} against effect {did:.4f})")
    den_t = mean(r["denominator"] for r in metric["treated"]["followup"]) / max(mean(r["denominator"] for r in metric["treated"]["baseline"]), 1e-12) - 1
    den_c = mean(mean(c["den_follow"]) / max(mean(c["den_base"]), 1e-12) - 1 for c in controls)
    if abs(den_t - den_c) > 0.15:
        material.append(f"staffing level changed by {den_t:+.0%} in the treated department versus {den_c:+.0%} in comparisons")
    for other in concurrent:
        where = "treated" if other["department"] == treated_dept else "comparison"
        if where == "treated" or other["department"] in result["comparison_departments"]:
            material.append(f"concurrent intervention '{other['intervention_label']}' in {where} department "
                            f"{other['department']} ({other['trial_key']})")
    explanations.extend({"explanation": m, "material": True} for m in material)

    if material and (beneficial or adverse):
        verdict = "confounded"
    elif beneficial:
        verdict = "supported"
    elif adverse:
        verdict = "adverse"
    else:
        verdict = "no_detectable_effect"
    return {**result, "verdict": verdict,
            "treated_change": round(d_treated, 6), "comparison_change": round(d_control, 6),
            "effect": round(did, 6), "standard_error": round(se, 6), "standard_error_analytic": round(se_analytic, 6), "interval_95": [round(x, 6) for x in ci],
            "t_critical": t, "placebo": placebo,
            "followup_mean_denominator": mean(r["denominator"] for r in metric["treated"]["followup"])}


def _economics(evidence: dict, metrics: list[dict]) -> dict:
    cost_in = evidence.get("cost") or {}
    direct = cost_in.get("direct")
    hours, rate = cost_in.get("labor_hours") or 0, cost_in.get("labor_rate")
    if direct is None or (hours and rate is None):
        return {"state": "unknown", "reason": "intervention cost not fully recorded"}
    cost = direct + (hours * rate if hours else 0)
    basis = evidence.get("economic_basis")
    lines, benefit, lo_b, hi_b, capacity = [], 0.0, 0.0, 0.0, 0.0
    for m in metrics:
        numerator = next(x["numerator"] for x in evidence["metrics"] if x["name"] == m["name"])
        if m["verdict"] != "supported":
            lines.append({"metric": m["name"], "attributable_benefit": 0.0,
                          "reason": f"no attributable benefit: verdict is {m['verdict']}"})
            continue
        unit = (basis or {}).get(numerator)
        if unit is None:
            lines.append({"metric": m["name"], "attributable_benefit": None,
                          "reason": f"no estimator-supplied unit value for {numerator}; benefit unknown, not zero"})
            continue
        sign = -1 if m["desired_direction"] == "decrease" else 1
        exposure = m["followup_mean_denominator"] * m["periods"]["followup"]
        units = sign * m["effect"] * exposure
        bounds = sorted(sign * x * exposure for x in m["interval_95"])
        value = unit["value_per_unit"]
        benefit += units * value
        lo_b += bounds[0] * value
        hi_b += bounds[1] * value
        hrs = unit.get("hours_per_unit")
        if hrs:
            capacity += units * hrs
        lines.append({"metric": m["name"], "units_avoided": round(units, 4), "units_interval": [round(b, 4) for b in bounds],
                      "value_per_unit": value, "unit": unit["unit"], "basis_source": unit["source"],
                      "attributable_benefit": round(units * value, 2),
                      "capacity_hours_recovered": round(units * hrs, 2) if hrs else None})
    supported = [m for m in metrics if m["verdict"] == "supported"]
    missing = [ln for ln in lines if ln.get("attributable_benefit") is None]
    if not supported:
        state = "no_attributable_benefit"
    elif missing:
        state = "partial" if len(missing) < len(supported) else "unknown"
    else:
        state = "computed"
    roi = roi_lo = roi_hi = None
    if state == "no_attributable_benefit":
        return {"state": state, "cost": round(cost, 2), "attributable_benefit": 0.0, "net_benefit": None,
                "roi": None, "roi_interval": None, "capacity_hours_recovered": 0.0, "lines": lines,
                "roi_note": "no benefit demonstrated, so no ROI is claimed; the cost was still incurred"}
    if cost > 0:
        roi = round((benefit - cost) / cost, 4)
        roi_lo, roi_hi = round((lo_b - cost) / cost, 4), round((hi_b - cost) / cost, 4)
    return {"state": state, "cost": round(cost, 2), "attributable_benefit": round(benefit, 2),
            "benefit_interval": [round(lo_b, 2), round(hi_b, 2)], "net_benefit": round(benefit - cost, 2),
            "roi": roi, "roi_interval": [roi_lo, roi_hi] if roi is not None else None,
            "roi_note": None if cost > 0 else "cost is zero; ROI undefined",
            "capacity_hours_recovered": round(capacity, 2), "lines": lines,
            "formula": "ROI = (attributable incremental benefit - intervention cost) / intervention cost"}


def evaluate(evidence: dict, *, min_periods: int = 4) -> dict:
    """Evaluate one ``axiom.intervention_evidence.v1`` packet. Pure and reproducible."""
    if not isinstance(evidence, dict) or evidence.get("schema") != EVIDENCE_SCHEMA:
        raise ValueError("an axiom.intervention_evidence.v1 packet is required")
    if not isinstance(min_periods, int) or min_periods < 2:
        raise ValueError("min_periods must be an integer of at least 2")
    metrics = [_metric(m, treated_dept=evidence["department"], concurrent=evidence.get("concurrent_interventions") or [],
                       min_periods=min_periods) for m in evidence["metrics"]]
    order = ("adverse", "confounded", "supported", "no_detectable_effect", "insufficient_evidence")
    present = {m["verdict"] for m in metrics}
    verdict = next(v for v in order if v in present)
    result = {
        "schema": SCHEMA, "trial_key": evidence["trial_key"], "department": evidence["department"],
        "intervention_label": evidence["intervention_label"], "context": evidence.get("context") or {},
        "verdict": verdict, "metrics": metrics, "economics": _economics(evidence, metrics),
        "participation": evidence.get("participation"),
        "method": {"estimator": "difference-in-differences of per-period rates", "interval": "t-based 95%",
                   "min_periods": min_periods, "placebo": "each comparison department as pseudo-treated",
                   "standard_error": "larger of period-variance and placebo spread (3+ comparison departments)"},
        "evidence_sha256": _sha(evidence),
        "limits": ["Association across comparable departments and windows, not proof of mechanism.",
                   "Period-level variation only; autocorrelation between weeks is not modeled.",
                   "Unit values come from the estimator and are not independently verified."],
    }
    result["evaluation_sha256"] = _sha(result)
    return result


CALIBRATION_SCHEMA = "bean.qcdsm.calibration_evaluation.v1"


def evaluate_calibration(evidence: dict, *, min_observations: int = 3, since: str | None = None) -> dict:
    """Is a module's baseline consistently off? Deterministic, from predicted-vs-actual pairs.

    Uses actual/baseline on a log scale when every value is positive (a ratio
    calibration), otherwise actual-baseline (a delta). Ratios are always relative
    to the raw baseline, so an approved calibration replaces, never stacks on,
    an earlier one. ``since`` restricts to observations made after a date, so a
    previous evaluation's evidence is not counted again when testing whether an
    approved calibration still holds.
    """
    if not isinstance(evidence, dict) or evidence.get("schema") != "axiom.calibration_evidence.v1":
        raise ValueError("an axiom.calibration_evidence.v1 packet is required")
    obs = [o for o in evidence["observations"] if since is None or o["predicted_at"] > since]
    for o in obs:
        for k in ("baseline_value", "actual_value"):
            if type(o[k]) not in (int, float) or not math.isfinite(o[k]):
                raise ValueError("observations need finite baseline and actual values")
    ratio = bool(obs) and all(o["baseline_value"] > 0 and o["actual_value"] > 0 for o in obs)
    values = [math.log(o["actual_value"] / o["baseline_value"]) if ratio else o["actual_value"] - o["baseline_value"]
              for o in obs]
    base = {"schema": CALIBRATION_SCHEMA, "module": evidence["module"], "decision_type": evidence["decision_type"],
            "segment": evidence["segment"], "segment_key": evidence["segment_key"], "kind": "ratio" if ratio else "delta",
            "observations": [o["prediction_key"] for o in obs], "since": since,
            "learned_through": max((o["predicted_at"] for o in obs), default=None),
            "jobs": sorted({o["job_number"] for o in obs if o.get("job_number")})}
    if len(values) < min_observations:
        result = {**base, "verdict": "insufficient_evidence",
                  "reason": f"{len(values)} closed predictions; at least {min_observations} required"}
    else:
        m = mean(values)
        se = math.sqrt(variance(values) / len(values))
        t = t_critical(len(values) - 1)
        lo, hi = m - t * se, m + t * se
        biased = lo > 0 or hi < 0
        estimate = math.exp(m) if ratio else m
        interval = [math.exp(lo), math.exp(hi)] if ratio else [lo, hi]
        result = {**base, "verdict": "supported" if biased else "no_detectable_effect",
                  "estimate": round(estimate, 6), "interval_95": [round(x, 6) for x in interval],
                  "log_mean": round(m, 6), "standard_error": round(se, 6), "t_critical": t,
                  "reason": ("baseline is consistently off" if biased else "errors are within normal variation")}
    result["evaluation_sha256"] = _sha(result)
    return result
