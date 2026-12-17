"""Physical-world constraints from PM Tracker, applied to routing and cost without double counting.

Input is PM Tracker's own ``equipment_status`` receipt (axiom-capability/1), which states
the evidence class behind every completion date. This module never upgrades evidence:

- every PM task ``verified_completion`` and current      -> ``eligible``
- any task verified but overdue                          -> ``ineligible`` (maintenance due)
- any task ``failed_completion``                         -> ``ineligible`` (last PM failed)
- any task only ``baseline_seed``, ``none`` or ``unconfirmed_result``, or verified but with no
  PM frequency (currency unknown)                        -> ``unverified``: a person confirms
                                                            condition before the machine is routed
- open high-priority maintenance request                 -> capacity at risk, flagged

Losses (downtime, scrap, rework, expedite) are recorded once per originating event in
``LossLedger``. Several modules may cite the same event; they are attributed to it, not summed.
"""
from __future__ import annotations

import hashlib
import json

HIGH = {"high", "urgent", "critical"}


def machine_eligibility(status_receipt: dict) -> dict:
    out = {}
    for m in status_receipt["machines"]:
        tasks = m["tasks"]
        reasons = []
        if not tasks:
            state = "unverified"
            reasons.append("no PM tasks on record")
        else:
            failed = [t for t in tasks if t["evidence"] == "failed_completion"]
            overdue = [t for t in tasks if t["evidence"] == "verified_completion" and t["verified_status"] == "overdue"]
            weak = [t for t in tasks if t["evidence"] not in ("verified_completion", "failed_completion")
                    or t["verified_status"] not in ("current", "overdue")]
            if failed:
                state = "ineligible"
                reasons += [f"{t['task_id']} last PM recorded as failed" for t in failed]
            elif overdue:
                state = "ineligible"
                reasons += [f"{t['task_id']} overdue since {t['verified_next_due']}" for t in overdue]
            elif weak:
                state = "unverified"
                reasons += [f"{t['task_id']}: only {t['evidence'].replace('_', ' ')}; completion not verified"
                            if t["evidence"] != "verified_completion"
                            else f"{t['task_id']}: completed, but no PM frequency, so currency cannot be established"
                            for t in weak]
            else:
                state = "eligible"
        urgent = [r for r in m["open_requests"] if str(r.get("priority", "")).lower() in HIGH]
        out[m["machine_id"]] = {"machine_id": m["machine_id"], "state": state, "reasons": reasons,
                                "capacity_at_risk": bool(urgent),
                                "open_requests": [r["request_number"] for r in m["open_requests"]]}
    return {"as_of": status_receipt["as_of"], "source_sha256": status_receipt["source_sha256"], "machines": out}


def route_operations(operations: list[dict], work_centers: dict, eligibility: dict) -> list[dict]:
    """Choose a machine per operation; never route silently to an unverified or ineligible machine.

    ``work_centers`` maps a process to candidate machine ids in preference order (site data).
    """
    routed = []
    for op in operations:
        candidates = work_centers.get(op["process"], [])
        states = [eligibility["machines"].get(m, {"machine_id": m, "state": "unverified",
                                                   "reasons": ["not in PM Tracker"], "capacity_at_risk": False})
                  for m in candidates]
        chosen = next((s for s in states if s["state"] == "eligible" and not s["capacity_at_risk"]), None) \
            or next((s for s in states if s["state"] == "eligible"), None)
        if chosen:
            routed.append({**op, "machine_id": chosen["machine_id"], "routing": "eligible",
                           "capacity_at_risk": chosen["capacity_at_risk"],
                           "passed_over": [{"machine_id": s["machine_id"], "state": s["state"], "reasons": s["reasons"]}
                                           for s in states if s is not chosen and s["state"] != "eligible"]})
        else:
            routed.append({**op, "machine_id": None,
                           "routing": "needs_human_confirmation" if any(s["state"] == "unverified" for s in states)
                           else "no_eligible_machine",
                           "candidates": [{"machine_id": s["machine_id"], "state": s["state"], "reasons": s["reasons"]}
                                          for s in states]})
    return routed


class LossLedger:
    """One row per originating loss event; modules attach to it instead of adding to it."""

    def __init__(self):
        self._events = {}

    def record(self, *, event_id: str, amount: float, category: str, module: str, cause: dict | None = None) -> dict:
        if amount < 0:
            raise ValueError("loss amount must be nonnegative")
        row = self._events.get(event_id)
        if row is None:
            row = self._events[event_id] = {"event_id": event_id, "amount": float(amount), "category": category,
                                            "cause": cause or {}, "cited_by": [module]}
            return {"counted": True, **row}
        if abs(row["amount"] - amount) > 1e-9:
            row.setdefault("conflicting_amounts", []).append({"module": module, "amount": float(amount)})
        if module not in row["cited_by"]:
            row["cited_by"].append(module)
        return {"counted": False, **row}

    def total(self) -> float:
        return round(sum(r["amount"] for r in self._events.values()), 2)

    def by_category(self) -> dict:
        out = {}
        for r in self._events.values():
            out[r["category"]] = round(out.get(r["category"], 0.0) + r["amount"], 2)
        return out

    def events(self) -> list[dict]:
        return [dict(r) for r in self._events.values()]

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.events(), sort_keys=True).encode()).hexdigest()
