"""Native resolution-based estimators BEAN can choose between (spatial, mathematical).

Each tool estimates a quantity at a requested resolution; finer is more
accurate and more expensive. They are deliberately ordinary numerical methods
so that what BEAN learns is *when to trust a cheap estimate*, not a trick of
one tool. Inputs are bounded JSON; no arbitrary code or expressions are run.
"""
from __future__ import annotations

import math

MAX_RESOLUTION = 4096


def _resolution(n):
    if type(n) is not int or not 1 <= n <= MAX_RESOLUTION:
        raise ValueError(f"resolution must be an integer 1..{MAX_RESOLUTION}")
    return n


CURVES = {
    # kind -> (point(t, p) for t in [0, 1], exact length)
    "parabola": (lambda t, p: (p["b"] * t, p["a"] * (p["b"] * t) ** 2),
                 lambda p: (p["b"] / 2) * math.sqrt(1 + 4 * p["a"] ** 2 * p["b"] ** 2)
                 + math.asinh(2 * p["a"] * p["b"]) / (4 * p["a"])),
    "catenary": (lambda t, p: (p["b"] * t, p["c"] * math.cosh(p["b"] * t / p["c"])),
                 lambda p: p["c"] * math.sinh(p["b"] / p["c"])),
    "spiral": (lambda t, p: (math.exp(p["k"] * p["T"] * t) * math.cos(p["T"] * t),
                             math.exp(p["k"] * p["T"] * t) * math.sin(p["T"] * t)),
               lambda p: math.sqrt(1 + p["k"] ** 2) / p["k"] * (math.exp(p["k"] * p["T"]) - 1)),
}


def _curve(spec):
    if not isinstance(spec, dict) or spec.get("kind") not in CURVES:
        raise ValueError(f"curve kind must be one of {sorted(CURVES)}")
    params = spec.get("params") or {}
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in params.values()):
        raise ValueError("curve parameters must be finite numbers")
    return CURVES[spec["kind"]], params


def polyline_length(curve, n):
    """Length of a drawn curve approximated by n straight segments (as a pen plotter would draw it)."""
    n = _resolution(n)
    (point, _), p = _curve(curve)
    pts = [point(i / n, p) for i in range(n + 1)]
    return {"estimate": sum(math.dist(a, b) for a, b in zip(pts, pts[1:])), "resolution": n, "cost_units": n}


def curve_length_exact(curve):
    """Closed-form arc length: the independent reference the polyline is checked against."""
    (_, exact), p = _curve(curve)
    return exact(p)


INTEGRANDS = {
    # kind -> (f(x, p), exact integral over [a, b])
    "poly": (lambda x, p: p["c0"] + p["c1"] * x + p["c2"] * x * x + p["c3"] * x ** 3,
             lambda a, b, p: sum(p[f"c{k}"] * (b ** (k + 1) - a ** (k + 1)) / (k + 1) for k in range(4))),
    "exp": (lambda x, p: math.exp(p["k"] * x),
            lambda a, b, p: (math.exp(p["k"] * b) - math.exp(p["k"] * a)) / p["k"]),
    "bump": (lambda x, p: 1.0 / (1.0 + p["k"] * (x - p["m"]) ** 2),
             lambda a, b, p: (math.atan(math.sqrt(p["k"]) * (b - p["m"])) - math.atan(math.sqrt(p["k"]) * (a - p["m"]))) / math.sqrt(p["k"])),
    "periodic": (lambda x, p: 1.0 + math.cos(2 * math.pi * p["k"] * x),
                 lambda a, b, p: (b - a) + (math.sin(2 * math.pi * p["k"] * b) - math.sin(2 * math.pi * p["k"] * a)) / (2 * math.pi * p["k"])),
}


def _integrand(spec):
    if not isinstance(spec, dict) or spec.get("kind") not in INTEGRANDS:
        raise ValueError(f"integrand kind must be one of {sorted(INTEGRANDS)}")
    params = spec.get("params") or {}
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in params.values()):
        raise ValueError("integrand parameters must be finite numbers")
    return INTEGRANDS[spec["kind"]], params


def midpoint_integral(integrand, a, b, n):
    """Composite midpoint rule with n panels."""
    n = _resolution(n)
    (f, _), p = _integrand(integrand)
    if not (math.isfinite(a) and math.isfinite(b) and b > a):
        raise ValueError("need finite a < b")
    h = (b - a) / n
    return {"estimate": h * sum(f(a + (i + .5) * h, p) for i in range(n)), "resolution": n, "cost_units": n}


def integral_exact(integrand, a, b):
    (_, exact), p = _integrand(integrand)
    return exact(a, b, p)


def register_estimation_tools(host):
    host.register("spatial.polyline_length", "Curve length by an n-segment polyline: {curve:{kind,params}, n:int}",
                  lambda args, task_ref: polyline_length(**args))
    host.register("math.midpoint_integral", "Definite integral by the midpoint rule: {integrand:{kind,params}, a, b, n}",
                  lambda args, task_ref: midpoint_integral(**args))
    return ["spatial.polyline_length", "math.midpoint_integral"]
