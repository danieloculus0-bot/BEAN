"""LLM-assisted discovery of intervention hypotheses (AXIOM QCDSM loop).

Predefined intervention categories would only find what someone already
expected. Here any BEAN reasoning adapter (``LLMAdapterBase``) may propose
unconventional relationships, for example that a voluntary shared lunch between
two office teams could shorten engineering-change turnaround.

What the model is and is not allowed to do:
- It sees aggregate department signals plus BEAN's recalled successes,
  failures and open contradictions, so it does not re-propose known failures
  blindly.
- Its output must be strict JSON in a fixed shape. Malformed output is
  rejected and reported, never repaired by guessing.
- Each proposal passes BEAN's existing speculation discipline and is stored as
  a ``hypothesis`` with ``forbidden_for_action``. Nothing it says counts as
  evidence. Only a measured, human-approved trial evaluated by
  ``intervention_evaluation`` can change a recommendation.
"""
from __future__ import annotations

import json
import re

from bean.reasoning.llm_adapter import LLMAdapterBase
from bean.speculation.discipline import run_full_discipline_check

SCHEMA = "bean.qcdsm.hypothesis_discovery.v1"
METRIC = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
MAX_HYPOTHESES = 5

PROMPT = """You are helping BEAN find candidate low-cost, voluntary, human-centered interventions that could improve
an operating metric in a manufacturing organization. Morale is the strategic lever across Quality, Cost,
Delivery and Safety, but every proposal is only a hypothesis to be tested.
Rules: aggregate departments only; never target or rank individuals; no discipline, surveillance or
pay-contingent ideas; do not repeat interventions listed as failed in a matching context unless you explain
what is different. Use hedged language.
Return ONLY JSON: {"hypotheses": [{"intervention": str, "metric_numerator": snake_case, "metric_denominator":
snake_case, "desired_direction": "decrease"|"increase", "mechanism": str, "falsification": str}]} with at most 5 items.
Situation and recalled experience:
"""


def _validate(item: object) -> dict:
    if not isinstance(item, dict):
        raise ValueError("hypothesis must be an object")
    keys = {"intervention", "metric_numerator", "metric_denominator", "desired_direction", "mechanism", "falsification"}
    if set(item) != keys:
        raise ValueError(f"hypothesis needs exactly {sorted(keys)}")
    for k in ("intervention", "mechanism", "falsification"):
        if not isinstance(item[k], str) or not item[k].strip() or len(item[k]) > 500:
            raise ValueError(f"{k} must be bounded text")
    for k in ("metric_numerator", "metric_denominator"):
        if not isinstance(item[k], str) or not METRIC.match(item[k]):
            raise ValueError(f"{k} must be a snake_case metric name")
    if item["desired_direction"] not in ("decrease", "increase"):
        raise ValueError("desired_direction must be decrease or increase")
    text = f"{item['intervention']} may change {item['metric_numerator']} because {item['mechanism']}"
    report = run_full_discipline_check(text, "hypothesis", "hypothetical", "forbidden_for_action")
    if not report["valid"]:
        raise ValueError("; ".join(report["failures"]))
    return {k: v.strip() if isinstance(v, str) else v for k, v in item.items()}


def discover(adapter: LLMAdapterBase, situation: dict, ledger, *, metric_name_for=None) -> dict:
    """Ask the adapter for hypotheses; store the valid ones as untested hypotheses."""
    if not isinstance(adapter, LLMAdapterBase):
        raise ValueError("a BEAN reasoning adapter is required")
    recalled = []
    for label in ledger.labels_for(situation["metric"]):
        c = ledger.conclusion(label, situation["metric"], situation.get("context") or {})
        recalled.append({"intervention": label, "decision": c["decision"], "reason": c["reason"]})
    packet = {"situation": situation, "recalled_experience": recalled}
    response = adapter.complete(PROMPT + json.dumps(packet, sort_keys=True), context=packet)
    result = {"schema": SCHEMA, "adapter": getattr(adapter, "adapter_name", "unknown"),
              "model": response.get("model_name"), "recalled_experience": recalled,
              "accepted": [], "rejected": []}
    if not response.get("ok"):
        result["rejected"].append({"reason": "adapter reported failure"})
        return result
    try:
        items = json.loads(response.get("raw_text") or "")["hypotheses"]
        if not isinstance(items, list):
            raise ValueError("hypotheses must be a list")
    except (ValueError, KeyError, TypeError) as exc:
        result["rejected"].append({"reason": f"unparseable model output: {exc}"})
        return result
    for raw in items[:MAX_HYPOTHESES]:
        try:
            item = _validate(raw)
        except ValueError as exc:
            result["rejected"].append({"item": raw, "reason": str(exc)})
            continue
        metric = (metric_name_for or (lambda n, d: f"{n}_rate"))(item["metric_numerator"], item["metric_denominator"])
        hid = ledger.ensure_hypothesis(item["intervention"], metric, item["desired_direction"],
                                       source=f"llm:{result['adapter']}:{result['model']}", mechanism=item["mechanism"])
        result["accepted"].append({**item, "metric": metric, "hypothesis_id": hid, "action_permission": "forbidden_for_action"})
    if len(items) > MAX_HYPOTHESES:
        result["rejected"].append({"reason": f"{len(items) - MAX_HYPOTHESES} hypotheses beyond the limit of {MAX_HYPOTHESES} ignored"})
    return result
