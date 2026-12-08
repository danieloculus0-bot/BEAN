"""Synthetic, seeded manufacturing data for the AXIOM QCDSM learning tests.

Fictional departments only. Counts are drawn from a fixed pseudo-random
generator so every run is identical. The "true" effects below are the
synthetic world's ground truth; real effects are unknown and must be measured.
"""
import random
from datetime import date, timedelta

START = date(2026, 1, 5)


def week_ends(first: int, count: int) -> list[str]:
    return [(START + timedelta(days=7 * (first + i))).isoformat() for i in range(count)]


def counts(seed: str, periods: list[str], scheduled: int, rate) -> list[dict]:
    """rate(i) -> probability per scheduled person in period i."""
    rng = random.Random(seed)
    return [{"period_end": p, "numerator": sum(rng.random() < rate(i) for _ in range(scheduled)), "denominator": scheduled}
            for i, p in enumerate(periods)]


def packet(*, trial_key, department, label, context, treated, comparisons, metric="absence_rate",
           numerator="absent_headcount", denominator="scheduled_headcount", direction="decrease",
           cost=None, basis=None, concurrent=None):
    return {"schema": "axiom.intervention_evidence.v1", "trial_key": trial_key, "department": department,
            "intervention_label": label, "hypothesis": "synthetic", "context": context,
            "windows": {"baseline": ["2026-01-05", "2026-03-23"], "followup": ["2026-03-30", "2026-06-15"]},
            "metrics": [{"name": metric, "numerator": numerator, "denominator": denominator,
                         "desired_direction": direction, "treated": treated,
                         "comparisons": [{"department": d, **s} for d, s in comparisons.items()]}],
            "cost": cost or {"direct": 250.0, "labor_hours": 4.0, "labor_rate": 30.0},
            "participation": {"count": 90, "eligible": 120},
            "economic_basis": basis, "concurrent_interventions": concurrent or []}


def windowed(seed, scheduled, base_rate, follow_rate, n_base=12, n_follow=12):
    base, follow = week_ends(0, n_base), week_ends(n_base, n_follow)
    return {"baseline": counts(seed + ":b", base, scheduled, lambda i: base_rate),
            "followup": counts(seed + ":f", follow, scheduled, lambda i: follow_rate)}


ABSENCE_BASIS = {"absent_headcount": {"value_per_unit": 300.0, "unit": "absence (one shift)",
                                      "source": "synthetic estimator rate: overtime premium to cover one shift",
                                      "hours_per_unit": 8.0}}
