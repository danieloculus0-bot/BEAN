"""BEAN Core's owned reasoning-learning loop and optional provider boundary.

No separate memory engine. The hash-chained ExperienceBank holds source-linked
lessons, measured policy selections, task-time decisions, and actual inference
receipts. Providers generate text only. BEAN controls selection and evidence.
Host-reported rewards remain unverified until independently judged.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import json
import math

from .experimental import ExperienceBank, TrialCase, material_for
from .native_skills import BEANReasoningSkills
from .judgment import choose_counsel
from .local_reasoner import LocalReasoner
from .interpretation_fidelity import context_for_interpretation
from .transfer_gate import evaluate_transfer
from .active_hypothesis import discover, act, generate
from .composition import CompositionLearner
from bean.optimization.autodev import canonical


def _required(value, name, maximum=3000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(name + " must be nonempty bounded text")
    return value.strip()


def _model_response(model, query, context, *, json_object=False, schema=None):
    """Adapt real generic model text or existing BEAN provider response."""
    if model is None or not callable(getattr(model, "complete", None)):
        raise ValueError("Actual configured reasoning model required; no fake fallback")
    # Recover structured local inference from PR #538 (81361246, 2026-11-24).
    structured = getattr(model, "complete_json", None)
    typed = getattr(model, "complete_schema", None)
    if schema is not None and callable(typed):
        reply = typed(query, context, schema=schema)
    else:
        reply = structured(query, context) if json_object and callable(structured) else model.complete(query, context)
    if isinstance(reply, dict):
        if reply.get("ok") is not True or not isinstance(reply.get("raw_text"), str):
            raise RuntimeError("Reasoning provider unavailable or produced invalid output")
        answer = reply["raw_text"]
        model_id = reply.get("model_name") or getattr(model, "model_name", None)
        provider_kind = reply.get("adapter_name") or getattr(model, "adapter_name", None)
        provider_id = reply.get("provider_response_id")
    elif isinstance(reply, str):
        answer = reply
        model_id = getattr(model, "model_id", None)
        provider_kind = getattr(model, "provider_kind", None)
        provider_id = None
    else:
        raise ValueError("Provider must return actual inference text")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 12000:
        raise ValueError("Provider returned empty or oversized inference")
    if not isinstance(model_id, str) or not model_id:
        raise ValueError("Unidentified model cannot earn a reasoning receipt")
    if provider_kind not in ("openai", "ollama", "openrouter", "local_llamacpp", "peer_inference", "real_model", "synthetic_fixture"):
        raise ValueError("Unknown provider identity cannot earn evidence")
    return answer.strip(), model_id, provider_kind, provider_id


class NativeReasoningService:
    """Unified callable Core surface: generate, remember, evaluate, decide."""

    def __init__(self, path, *, model=None):
        self.path = Path(path)
        self.bank = ExperienceBank(self.path)
        self.skills = BEANReasoningSkills(self.bank)
        self.local = LocalReasoner(self.bank)
        self.compositions = CompositionLearner(self.bank)
        self.model = model
        self.closed = False

    def discover_analogy(self, *, domain, task_ref, source_ref,
                         probe_ids, observe, reward, budget=12,
                         method="disagreement", seed=0,
                         validation_probe_ids=None, include_products=False):
        """Generate numeric control hypotheses and seek distinguishing evidence.

        No source policy or expert candidate is supplied. The callbacks are
        actual resettable host environment interactions, not synthetic proof
        of general reasoning. SHA-chained evidence persists, including failures.
        """
        if self.closed:
            raise ValueError("Reasoning memory is closed")
        domain = _required(domain, "domain", 100).casefold()
        task_ref = _required(task_ref, "task_ref", 200)
        source_ref = _required(source_ref, "source_ref", 500)
        result = discover(
            probe_ids=probe_ids, observe=observe, reward=reward,
            budget=budget, method=method, seed=seed,
            validation_probe_ids=validation_probe_ids,
            include_products=include_products)
        entry = {
            "schema": "bean.adaptive_lab026.v1",
            "experiment": "bean.native.active_hypothesis.v1",
            "domain": domain, "task_ref": task_ref,
            "source_ref": source_ref, "decision": result,
            "outcome_origin": "host_observation_and_reward",
            "independently_authenticated": False,
        }
        receipt_id = sha256(canonical(entry)).hexdigest()
        tip = self.bank.record_trial(entry)
        return {**result, "receipt_id": receipt_id,
                "journal_tip": tip, "evidence_retained": True,
                "external_model_invoked": False}

    def revise_discovered_analogy(self, *, parent_receipt_id, domain, task_ref,
                                  source_ref, probe_ids, observe, reward,
                                  budget=12, method="disagreement", seed=0,
                                  min_gain=0.08, validation_probe_ids=None,
                                  include_products=False, prior_mode="concrete"):
        """Reevaluate a saved numeric rule using fresh matched host feedback.

        The new decision is separately journaled; the parent decision and
        negative observations remain intact. Host rewards are not verified.

        ``prior_mode="concrete"`` (legacy) lets the parent's exact rule steer
        scarce probes. ``prior_mode="lineage"`` first measures, from this
        lineage's own accepted rules, which abstraction level actually
        persisted (exact rule, rule form with operands, or rule form only).
        Only that level is carried forward: an exact level uses the legacy
        concrete prior; a coarser level focuses probes and training ties on
        same-form hypotheses; no persistent level means generic search.
        Both modes keep the same reward budget, gates and acceptance rules.
        """
        from .active_hypothesis import (_vector, _sensor_fingerprint,
                                        abstraction_persistence,
                                        focus_rules_for)
        import math

        if self.closed:
            raise ValueError("Reasoning memory is closed")
        domain = _required(domain, "domain", 100).casefold()
        task_ref = _required(task_ref, "task_ref", 200)
        source_ref = _required(source_ref, "source_ref", 500)
        parent_receipt_id = _required(parent_receipt_id, "parent_receipt_id", 64)
        if (type(min_gain) not in (int, float) or not math.isfinite(min_gain)
                or min_gain < 0):
            raise ValueError("min_gain must be finite and nonnegative")
        if prior_mode not in ("concrete", "lineage"):
            raise ValueError("prior_mode must be 'concrete' or 'lineage'")

        trials = [event["data"] for event in self.bank.journal.events()
                  if event["kind"] == "trial" and event["data"].get(
                      "experiment") == "bean.native.active_hypothesis.v1"]
        by_receipt = {sha256(canonical(trial)).hexdigest(): trial
                      for trial in trials}
        if parent_receipt_id not in by_receipt:
            raise ValueError("Unknown previous hypothesis receipt")
        if by_receipt[parent_receipt_id]["domain"] != domain:
            raise ValueError("Revision domain differs from parent")

        # Treat every previously sampled probe in the ancestry as used
        # evidence: repeating it cannot count as fresh learning.
        used_probes, used_sensor_states, seen_receipts = set(), set(), set()
        lineage_rules = []  # newest first while walking the ancestry
        complete_observation_history = True
        complete_sensor_history = True
        cursor = parent_receipt_id
        while cursor:
            if cursor in seen_receipts or cursor not in by_receipt:
                raise ValueError("Invalid hypothesis revision ancestry")
            seen_receipts.add(cursor)
            previous = by_receipt[cursor]["decision"]
            lineage_rules.append(previous.get("selected_rule")
                                 if previous.get("status") == "provisional_rule"
                                 else None)
            observed = previous.get("observed_probe_ids")
            if observed is None:
                # Historical receipts retained rewarded probes, not every
                # sensor observation. Do not misrepresent that limitation.
                complete_observation_history = False
                observed = [row["probe_id"] for row in previous["records"]]
            used_probes.update(observed)
            fingerprints = previous.get("observed_sensor_fingerprints")
            if (isinstance(fingerprints, dict) and
                    set(fingerprints) == set(observed) and
                    all(isinstance(v, str) and len(v) == 64
                        and all(c in "0123456789abcdef" for c in v)
                        for v in fingerprints.values())):
                used_sensor_states.update(fingerprints.values())
            else:
                # Old immutable receipts have only rewarded observations.
                # Compare everything actually retained, but never claim
                # complete sensor independence from those legacy ancestors.
                complete_sensor_history = False
                used_sensor_states.update(
                    _sensor_fingerprint(row["sensors"])
                    for row in previous["records"])
                if previous.get("validation"):
                    used_sensor_states.update(
                        _sensor_fingerprint(row["sensors"])
                        for row in previous["validation"]["records"])
            cursor = previous.get("parent_receipt_id")
        if (not isinstance(probe_ids, (tuple, list)) or
                any(not isinstance(pid, str) for pid in probe_ids) or
                set(probe_ids) & used_probes):
            raise ValueError("Revision requires unseen probe IDs")
        if (validation_probe_ids is not None and
                isinstance(validation_probe_ids, (tuple, list)) and
                set(validation_probe_ids) & used_probes):
            raise ValueError("Revision requires unseen validation probe IDs")

        parent = by_receipt[parent_receipt_id]["decision"]
        dimensions = len(parent["records"][0]["sensors"])
        current_states = set()

        def observe_fresh(pid):
            # discover() observes its entire development/validation pool
            # before calling reward(). Reject relabelled observations here,
            # before spending any host reward evaluations.
            sensors = _vector(observe(pid), dimensions=dimensions)
            fingerprint = _sensor_fingerprint(sensors)
            if fingerprint in used_sensor_states:
                raise ValueError("Revision requires unseen sensor states")
            if fingerprint in current_states:
                raise ValueError("Revision requires distinct fresh sensor states")
            current_states.add(fingerprint)
            return sensors

        prior = parent.get("selected_rule")
        # The prior must come from the actual persisted SHA journal, not a
        # caller-supplied answer. Only a structurally valid grammar rule can
        # bias the fresh experiment; unsupported priors remain evidence but
        # cannot silently expand the hypothesis language.
        grammar = generate(dimensions, include_products=include_products)
        usable_prior = prior if prior in grammar else None
        probe_prior, focus, abstraction = usable_prior, None, None
        if prior_mode == "lineage":
            # BEAN measures persistence from its own accepted history; the
            # host does not label which property of a task is stable.
            abstraction = abstraction_persistence(lineage_rules[::-1])
            level = abstraction["level"]
            probe_prior = usable_prior if level == "exact" else None
            if level not in (None, "exact"):
                focus = focus_rules_for(
                    level, abstraction["reference_rule"], grammar) or None
        fresh = discover(probe_ids=probe_ids, observe=observe_fresh, reward=reward,
                         budget=budget, method=method, seed=seed,
                         validation_probe_ids=validation_probe_ids,
                         include_products=include_products,
                         prior_rule=probe_prior if method == "disagreement" else None,
                         focus_rules=focus if method == "disagreement" else None)
        fresh["retained_prior_eligible_for_probing"] = usable_prior is not None
        if abstraction is not None:
            fresh["prior_mode"] = "lineage"
            fresh["lineage_abstraction"] = {
                **abstraction,
                "applied": ("concrete_prior" if probe_prior is not None
                            and method == "disagreement"
                            else "focus" if focus and method == "disagreement"
                            else "none"),
                "measured_from": "own_accepted_revision_ancestry",
                "host_supplied_family_label": False,
            }
        prior_regret = None
        if prior is not None:
            loss = 0.0
            for row in fresh["records"]:
                sensors = _vector(row["sensors"], dimensions=dimensions)
                rewards = dict(row["rewards_by_action"])
                loss += max(rewards.values()) - rewards[act(prior, sensors)]
            prior_regret = loss / len(fresh["records"])
        advantage = (None if prior_regret is None
                     else prior_regret - fresh["best_loss_per_probe"])

        prior_validation_regret = None
        validation_advantage = None
        if validation_probe_ids is not None and prior is not None:
            checks = fresh["validation"]["records"]
            prior_validation_regret = sum(
                max(dict(row["rewards_by_action"]).values()) -
                dict(row["rewards_by_action"])[act(prior, row["sensors"])]
                for row in checks) / len(checks)
            if fresh["validation"]["mean_regret"] is not None:
                validation_advantage = (
                    prior_validation_regret - fresh["validation"]["mean_regret"])
        if fresh["selected_rule"] is not None and (
                prior is None or advantage > min_gain) and (
                validation_probe_ids is None or prior is None or
                validation_advantage > min_gain):
            selected = fresh["selected_rule"]
            change = "updated_from_fresh_feedback"
        elif prior is not None and (
                (prior_validation_regret <= 0.12)
                if validation_probe_ids is not None
                else (prior_regret <= 0.12)):
            selected = prior
            change = "retained_after_fresh_feedback"
        else:
            selected = None
            change = "abstained_insufficient_fresh_support"

        # Validation originally measures the newly proposed candidate.
        # If revision retains the parent instead, do not report the
        # candidate's rejection as the final selected policy's performance.
        # Keep both measurements intact for honest evidence reconstruction.
        if validation_probe_ids is not None:
            selected_validation_regret = None
            if selected is not None:
                checks = fresh["validation"]["records"]
                selected_validation_regret = sum(
                    max(dict(row["rewards_by_action"]).values()) -
                    dict(row["rewards_by_action"])[act(selected, row["sensors"])]
                    for row in checks) / len(checks)
            fresh["validation"].update({
                "selected_policy_origin": (
                    "parent" if change == "retained_after_fresh_feedback"
                    else "candidate" if change == "updated_from_fresh_feedback"
                    else "abstain"),
                "selected_policy_mean_regret": selected_validation_regret,
                "selected_policy_passed": (
                    selected_validation_regret is not None and
                    selected_validation_regret <= fresh["validation"]["tolerance"]),
            })

        fresh.update({
            "parent_receipt_id": parent_receipt_id,
            "revision_decision": change,
            "prior_regret_per_probe": prior_regret,
            "fresh_advantage_per_probe": advantage,
            "prior_validation_regret": prior_validation_regret,
            "validation_advantage": validation_advantage,
            "minimum_change_advantage": float(min_gain),
            "previous_evidence_preserved": True,
            "ancestry_observation_coverage": (
                "all_observed_probe_ids" if complete_observation_history
                else "legacy_rewarded_probe_ids_only"),
            "ancestry_sensor_coverage": (
                "all_observed_sensor_states" if complete_sensor_history
                else "legacy_rewarded_sensor_states_only"),
            "sensor_state_reuse_rejected_before_rewards": True,
            "independent_validation": False,
            "selected_rule": selected,
            "status": "provisional_rule" if selected is not None else "abstain",
            "failure_reason": (None if selected is not None
                               else "insufficient_evidence_or_model_mismatch"),
        })
        fresh.pop("evidence_sha256", None)
        fresh["evidence_sha256"] = sha256(json.dumps(
            fresh, sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode()).hexdigest()
        entry = {
            "schema": "bean.adaptive_lab026.v1",
            "experiment": "bean.native.active_hypothesis.v1",
            "domain": domain, "task_ref": task_ref, "source_ref": source_ref,
            "decision": fresh,
            "outcome_origin": "host_observation_and_reward",
            "independently_authenticated": False,
        }
        receipt_id = sha256(canonical(entry)).hexdigest()
        tip = self.bank.record_trial(entry)
        return {**fresh, "receipt_id": receipt_id, "journal_tip": tip,
                "evidence_retained": True, "external_model_invoked": False}

    def use_discovered_analogy(self, *, receipt_id, sensors):
        """Replay an empirically selected rule from the durable BEAN ledger."""
        if self.closed:
            raise ValueError("Reasoning memory is closed")
        candidates = [e["data"] for e in self.bank.journal.events()
                      if e["kind"] == "trial" and
                      e["data"].get("experiment") == "bean.native.active_hypothesis.v1"]
        for entry in reversed(candidates):
            if sha256(canonical(entry)).hexdigest() != receipt_id:
                continue
            stored = entry["decision"]
            if stored["status"] != "provisional_rule":
                return {"status": "abstain", "reason": "no_accepted_hypothesis"}
            from .active_hypothesis import _vector
            numbers = _vector(sensors)
            # Index validity alone is insufficient: a retained rule is tied
            # to the complete observed sensor layout, including unused channels.
            expected_dimensions = len(stored["records"][0]["sensors"])
            if len(numbers) != expected_dimensions:
                raise ValueError("Incompatible sensor layout")
            rule = stored["selected_rule"]
            if (rule["lhs"] is not None and rule["lhs"] >= len(numbers)) or (
                    rule["rhs"] is not None and rule["rhs"] >= len(numbers)):
                raise ValueError("Incompatible sensor layout")
            return {"status": "provisional_action",
                    "action": act(rule, numbers),
                    "hypothesis": rule, "receipt_id": receipt_id,
                    "independent_validation": False}
        raise ValueError("Unknown active hypothesis receipt")

    def transfer_discovered_analogy(self, *, source_receipt_id, target_domain,
                                    task_ref, source_ref, probe_ids, observe,
                                    reward, margin=0.0,
                                    validation_probe_ids=None):
        """Test a saved self-discovered rule in another domain against no-op.

        Candidate comes from BEAN's journal, not the host. Both policies face
        identical resettable target probes, with one reward per distinct action.
        Transfer is provisional; separate blind target cases are required to
        establish generalization. No model weights, actions or hardware change.
        """
        from .active_hypothesis import _vector
        if self.closed:
            raise ValueError("Reasoning memory is closed")
        source_receipt_id = _required(source_receipt_id, "source_receipt_id", 64)
        target_domain = _required(target_domain, "target_domain", 100).casefold()
        task_ref = _required(task_ref, "task_ref", 200)
        source_ref = _required(source_ref, "source_ref", 500)
        trials = [e["data"] for e in self.bank.journal.events()
                  if e["kind"] == "trial"]
        sources = {sha256(canonical(t)).hexdigest(): t for t in trials
                   if t.get("experiment") == "bean.native.active_hypothesis.v1"}
        if source_receipt_id not in sources:
            raise ValueError("Unknown self-discovered source receipt")
        parent = sources[source_receipt_id]
        if parent["domain"] == target_domain:
            raise ValueError("Transfer requires a different target domain")
        learned = parent["decision"]
        if learned.get("status") != "provisional_rule" or not learned.get("selected_rule"):
            raise ValueError("Source receipt has no selected hypothesis")
        if (not isinstance(probe_ids, (list, tuple)) or
                not 3 <= len(probe_ids) <= 16 or
                any(not isinstance(p, str) or not 0 < len(p) <= 128
                    for p in probe_ids) or len(set(probe_ids)) != len(probe_ids)):
            raise ValueError("Require 3..16 unique target probe IDs")
        if not callable(observe) or not callable(reward):
            raise ValueError("Observation and host reward callbacks required")
        if type(margin) not in (int, float) or not math.isfinite(margin) or margin < 0:
            raise ValueError("Margin must be finite and nonnegative")
        if validation_probe_ids is not None and (
                not isinstance(validation_probe_ids, (list, tuple))
                or not 3 <= len(validation_probe_ids) <= 16
                or any(not isinstance(p, str) or not 0 < len(p) <= 128
                       for p in validation_probe_ids)
                or len(set(validation_probe_ids)) != len(validation_probe_ids)
                or set(validation_probe_ids) & set(probe_ids)):
            raise ValueError("Require disjoint 3..16 target validation probe IDs")

        prior_seen = set()
        complete_source_history = True
        seen_receipts = set()
        cursor = source_receipt_id
        while cursor:
            if cursor in seen_receipts or cursor not in sources:
                raise ValueError("Invalid source hypothesis ancestry")
            seen_receipts.add(cursor)
            previous = sources[cursor]["decision"]
            observed = previous.get("observed_probe_ids")
            if observed is None:
                complete_source_history = False
                observed = [row["probe_id"] for row in previous["records"]]
            prior_seen.update(observed)
            cursor = previous.get("parent_receipt_id")
        for previous in trials:
            if (previous.get("experiment") == "bean.native.discovered_transfer.v1"
                    and previous.get("decision", {}).get("source_receipt_id")
                    == source_receipt_id
                    and previous.get("domain") == target_domain):
                prior_seen.update(previous["decision"]["observed_probe_ids"])
        all_probe_ids = list(probe_ids) + list(validation_probe_ids or ())
        if set(all_probe_ids) & prior_seen:
            raise ValueError("Transfer requires fresh target probe IDs")

        dimensions = len(learned["records"][0]["sensors"])
        views = {p: _vector(observe(p), dimensions=dimensions)
                 for p in all_probe_ids}
        # A different ID does not establish a new observation. Apply the
        # same exact-state anti-recycling gate to *all* target trials, even
        # when optional validation is omitted. Otherwise the legacy path
        # can earn transfer credit from relabelled development observations.
        # This is not a claim of statistical or hidden-state independence.
        def sensor_digest(sensors):
            return sha256(canonical(sensors)).hexdigest()

        current_states = [sensor_digest(views[p]) for p in all_probe_ids]
        stage = "validation" if validation_probe_ids is not None else "development"
        if len(set(current_states)) != len(current_states):
            raise ValueError(
                "Target " + stage + " requires distinct observed sensor states")
        previous_states = set()
        for previous in trials:
            if (previous.get("experiment") !=
                    "bean.native.discovered_transfer.v1"
                    or previous.get("domain") != target_domain):
                continue
            for observation in previous.get("decision", {}).get(
                    "observations", ()):
                if "sensors" in observation:
                    previous_states.add(sensor_digest(observation["sensors"]))
        if set(current_states) & previous_states:
            raise ValueError(
                "Target " + stage + " requires fresh observed sensor states")
        source_rule = learned["selected_rule"]
        action_cache = {}
        measured = {}
        host_failure = {}
        reward_attempts = []

        class _HostRewardFailure(Exception):
            """Distinguish failed host measurements from invalid API inputs."""

        def paired_reward(policy, case):
            action = act(source_rule, views[case]) if policy == "source_rule" else 0
            key = (case, action)
            if key not in measured:
                reward_attempts.append({"probe_id": case, "action": action})
                try:
                    value = reward(case, action)
                except Exception as exc:
                    host_failure.update({
                        "probe_id": case, "policy": policy, "action": action,
                        "error_class": type(exc).__name__,
                    })
                    raise _HostRewardFailure from None
                if type(value) not in (int, float) or not math.isfinite(value):
                    host_failure.update({
                        "probe_id": case, "policy": policy, "action": action,
                        "error_class": "InvalidReward",
                    })
                    raise _HostRewardFailure from None
                measured[key] = float(value)
            action_cache.setdefault(case, {})[policy] = action
            return measured[key]

        def completed_pairs(probes):
            # Reconstruct ONLY pairs with both host rewards observed. An
            # interrupted pair must never be scored as a complete success.
            pairs = []
            for case in probes:
                actions = action_cache.get(case, {})
                if "source_rule" not in actions or "stay_0" not in actions:
                    continue
                first = measured.get((case, actions["source_rule"]))
                second = measured.get((case, actions["stay_0"]))
                if first is None or second is None:
                    continue
                pairs.append({
                    "probe_id": case, "retained_reward": first,
                    "alternative_reward": second, "difference": first - second,
                })
            return pairs

        def incomplete_result(stage, development=None):
            dev_pairs = completed_pairs(probe_ids)
            val_pairs = completed_pairs(validation_probe_ids or ())
            return {
                "schema": "bean.native.selective_transfer.v1",
                "retained": "source_rule", "alternative": "stay_0",
                "pairs": dev_pairs, "number_of_pairs": len(dev_pairs),
                "average_advantage": None, "required_margin": float(margin),
                "selected": None, "transfer_accepted": False,
                "decision": "reject_or_abstain",
                "comparison_result": "host_reward_failed_abstain",
                "measured_in": "paired_probe_reward",
                "oracle_labels_used": False, "heldout_data_used": False,
                "independent_verification": False,
                "development_selected": (
                    development["selected"] if development else None),
                "validation_selected": None,
                "target_validation": ({
                    "status": "incomplete", "pairs": val_pairs,
                    "number_of_pairs": len(val_pairs),
                    "source_policy_frozen_before_validation": True,
                    "used_for_candidate_selection": False,
                    "final_blind_benchmark": False,
                } if stage == "validation" else None),
                "validation_failure": (
                    "host_reward_failed" if stage == "validation"
                    else "validation_not_run"),
                "host_reward_failure": {**host_failure, "stage": stage},
                "completed_reward_observations": [
                    {"probe_id": case, "action": action, "reward": value}
                    for (case, action), value in measured.items()
                ],
                "reward_attempts": len(reward_attempts),
            }

        try:
            result = evaluate_transfer(
                retained="source_rule", alternative="stay_0",
                probe_ids=probe_ids, reward=paired_reward, margin=margin)
        except _HostRewardFailure:
            result = incomplete_result("development")
        else:
            development_selected = result["selected"]
            if validation_probe_ids is not None:
                # Freeze development choice. A failed host measurement
                # cannot silently select a replacement or erase the
                # completed development/validation observations.
                try:
                    validation = evaluate_transfer(
                        retained="source_rule", alternative="stay_0",
                        probe_ids=validation_probe_ids,
                        reward=paired_reward, margin=margin)
                except _HostRewardFailure:
                    result = incomplete_result("validation", development=result)
                else:
                    result["target_validation"] = {
                        **validation,
                        "source_policy_frozen_before_validation": True,
                        "used_for_candidate_selection": False,
                        "final_blind_benchmark": False,
                    }
                    result["development_selected"] = development_selected
                    result["validation_selected"] = validation["selected"]
                    if development_selected != validation["selected"]:
                        result["selected"] = None
                        result["transfer_accepted"] = False
                        result["decision"] = "reject_or_abstain"
                        result["comparison_result"] = "validation_disagreement_abstain"
                        result["validation_failure"] = "development_validation_disagree"
                    else:
                        result["validation_failure"] = None
        result.update({
            "schema": "bean.native.discovered_transfer.v1",
            "candidate_generator": "recovered_native_hypothesis",
            "source_receipt_id": source_receipt_id,
            "source_domain": parent["domain"],
            "target_domain": target_domain,
            "source_hypothesis": source_rule,
            "sensor_dimensions": dimensions,
            "observed_probe_ids": all_probe_ids,
            "development_probe_ids": list(probe_ids),
            "target_validation_probe_ids": list(validation_probe_ids or ()),
            "observations": [{"probe_id": p, "sensors": views[p],
                              "policy_actions": action_cache.get(p, {})}
                             for p in all_probe_ids],
            "reward_calls": len(measured),
            "reward_attempts": len(reward_attempts),
            "source_ancestry_observation_coverage": (
                "complete" if complete_source_history else "legacy_partial"),
            "target_validation_used": validation_probe_ids is not None,
            "final_heldout_used": False,
            "independently_authenticated": False,
        })
        result.pop("evidence_sha256", None)
        result["evidence_sha256"] = sha256(json.dumps(
            result, sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode()).hexdigest()
        entry = {
            "schema": "bean.adaptive_lab026.v1",
            "experiment": "bean.native.discovered_transfer.v1",
            "domain": target_domain, "task_ref": task_ref, "source_ref": source_ref,
            "decision": result, "outcome_origin": "host_measured",
            "independently_authenticated": False,
        }
        receipt_id = sha256(canonical(entry)).hexdigest()
        tip = self.bank.record_trial(entry)
        return {**result, "receipt_id": receipt_id, "journal_tip": tip,
                "evidence_retained": True, "external_model_invoked": False}

    def use_tested_transfer(self, *, transfer_receipt_id, sensors):
        """Apply only the policy selected in an auditable transfer receipt."""
        from .active_hypothesis import _vector
        if self.closed:
            raise ValueError("Reasoning memory is closed")
        transfers = [e["data"] for e in self.bank.journal.events()
                     if e["kind"] == "trial" and e["data"].get(
                         "experiment") == "bean.native.discovered_transfer.v1"]
        for entry in reversed(transfers):
            if sha256(canonical(entry)).hexdigest() != transfer_receipt_id:
                continue
            decision = entry["decision"]
            numbers = _vector(sensors, dimensions=decision["sensor_dimensions"])
            chosen = decision["selected"]
            if chosen is None:
                return {"status": "abstain", "reason": "unproven_transfer",
                        "receipt_id": transfer_receipt_id}
            if chosen not in ("source_rule", "stay_0"):
                raise ValueError("Unknown tested transfer policy")
            return {
                "status": "provisional_action",
                "action": (act(decision["source_hypothesis"], numbers)
                           if chosen == "source_rule" else 0),
                "policy_origin": chosen,
                "receipt_id": transfer_receipt_id,
                "independent_validation": False,
            }
        raise ValueError("Unknown transfer receipt")

    def test_analogy(self, *, domain, task_ref, source_ref, retained,
                     alternative, probe_ids, reward, margin=0.0):
        """Use local paired interventions to accept or reject a proposed transfer.

        Both candidates are caller-provided. Their outcomes are measured by
        an actual environment callback, retained in Core's SHA evidence bank.
        This does not generate abstractions or authenticate host feedback.
        """
        if self.closed:
            raise ValueError("Reasoning memory is closed")
        domain = _required(domain, "domain", 100).casefold()
        task_ref = _required(task_ref, "task_ref", 200)
        source_ref = _required(source_ref, "source_ref", 500)
        decision = evaluate_transfer(
            retained=retained, alternative=alternative,
            probe_ids=probe_ids, reward=reward, margin=margin)
        entry = {
            "schema": "bean.adaptive_lab026.v1",
            "experiment": "bean.native.selective_transfer.v1",
            "domain": domain, "task_ref": task_ref,
            "source_ref": source_ref,
            "decision": decision, "outcome_origin": "host_measured",
            "independent_verification": False,
        }
        receipt_id = sha256(canonical(entry)).hexdigest()
        tip = self.bank.record_trial(entry)
        return {**decision, "receipt_id": receipt_id,
                "journal_tip": tip, "lesson_retained": True,
                "model_invoked": False}

    def _model(self, model=None):
        selected = model if model is not None else self.model
        if selected is None:
            raise ValueError("No reasoning model configured; model calls are not simulated")
        return selected

    def reflect(self, *, domain, task_id, observed, expected,
                adjustment_hypothesis, evidence_refs):
        return self.skills.reflect(
            domain=domain, task_id=task_id, observed=observed,
            expected=expected, adjustment_hypothesis=adjustment_hypothesis,
            evidence_refs=evidence_refs)

    def retain_skill(self, *, domain, name, steps, passed, evidence_refs):
        return self.skills.retain_skill(
            domain=domain, name=name, steps=steps, passed=passed,
            evidence_refs=evidence_refs)

    def propose_instruction(self, *, domain, instruction, evidence_refs):
        return self.skills.propose_instruction(
            domain=domain, instruction=instruction, evidence_refs=evidence_refs)

    def recall(self, *, domain, query, strategy=None, limit=3):
        return self.skills.recall(domain=domain, query=query,
                                  strategy=strategy, limit=limit)

    def recall_analogies(self, *, domain, query, limit=3):
        """Find unverified similarities across existing domain-tagged lessons."""
        return self.skills.recall_analogies(domain=domain, query=query, limit=limit)

    def learn_local(self, *, domain, task_ref, examples, evidence_refs):
        """Generate/test/retain a symbolic rule locally, without model tokens."""
        return self.local.learn(domain=domain, task_ref=task_ref,
                                examples=examples, evidence_refs=evidence_refs)

    def compare_compositions(self, *, domain, task_ref, examples, evidence_refs):
        """Evaluate matched alternatives and retain reason-coded outcomes."""
        return self.compositions.compare(
            domain=domain, task_ref=task_ref,
            examples=examples, evidence_refs=evidence_refs)

    def propose_compositions(self, *, domain, task_ref, query):
        """Discover candidate combinations without assuming or retaining an answer."""
        return self.compositions.propose(
            domain=domain, task_ref=task_ref, query=query)

    def learn_composition(self, *, domain, task_ref, examples, evidence_refs):
        """Search combinations of retained rules and prove a unique development fit."""
        return self.compositions.learn(domain=domain, task_ref=task_ref,
                                       examples=examples, evidence_refs=evidence_refs)

    def reason_composed(self, *, domain, task_ref, query):
        """Apply a source-linked multi-rule program with bounded abstention."""
        return self.compositions.reason(domain=domain, task_ref=task_ref, query=query)

    def reason_local(self, *, domain, task_ref, query):
        """Local primitive first, then a discovered composition, no provider."""
        primitive = self.local.reason(domain=domain, task_ref=task_ref, question=query)
        if primitive["status"] == "locally_solved":
            return primitive
        composed = self.reason_composed(domain=domain, task_ref=task_ref, query=query)
        if composed["status"] == "locally_solved" or (
                composed["reason"] != "unsupported_composite_question"):
            return composed
        return primitive

    def reason_auto(self, *, domain, task_ref, query,
                    allow_provider=False, model=None):
        """BEAN first. A provider is used ONLY when the caller opts in.

        An unknown/ambiguous local result cannot secretly trigger cost.
        The existing reasoning selection and judgment rules remain intact.
        """
        if type(allow_provider) is not bool:
            raise ValueError("Explicit Boolean provider opt-in required")
        local = self.reason_local(domain=domain, task_ref=task_ref, query=query)
        if local["status"] == "locally_solved":
            return local
        selected_model = model if model is not None else self.model
        # A locally hosted llama.cpp engine has NO API token charges and NO
        # remote provider fallback. Use it after BEAN's symbolic learning
        # abstains, even when paid/cloud provider use is not authorized.
        if getattr(selected_model, "adapter_name", None) == "local_llamacpp":
            try:
                result = self.reason(
                    domain=domain, task_ref=task_ref, query=query,
                    model=selected_model)
            except RuntimeError:
                return {**local, "status": "local_model_unavailable",
                        "local_model_invoked": True,
                        "failed_inference_attempt_logged": True,
                        "external_provider_skipped": True,
                        "external_cost_usd": 0}
            return {**result, "local_attempt": local["reason"],
                    "local_model_invoked": True,
                    "external_provider_skipped": True,
                    "external_cost_usd": 0}
        if not allow_provider:
            return {**local, "external_provider_skipped": True}
        result = self.reason(
            domain=domain, task_ref=task_ref, query=query, model=model)
        return {**result, "local_attempt": local["reason"],
                "external_provider_skipped": False}

    def generate(self, *, domain, task_ref, examples, evidence_refs, model=None):
        """Ask an actual reasoning model to formulate a candidate lesson.

        The examples are all development data supplied by the host. The
        generated lesson is UNVERIFIED until BEAN's measured selection.
        """
        domain = _required(domain, "domain", 100).casefold()
        task_ref = _required(task_ref, "task_ref", 200)
        if (not isinstance(examples, list) or not 2 <= len(examples) <= 8
                or any(not isinstance(item, dict)
                       or set(item) != {"question", "answer"}
                       for item in examples)):
            raise ValueError("Need 2..8 development question/answer examples")
        bounded = [{
            "question": _required(item["question"], "question", 1000),
            "answer": _required(item["answer"], "answer", 1000)
        } for item in examples]
        request = ("Induce a reusable procedure for domain " + domain +
                   " from ONLY these observed development examples. "
                   "Respond with a concise general rule, not example answers. "
                   "Do not assume this rule is verified:\n" +
                   json.dumps(bounded, separators=(",", ":"), ensure_ascii=False))
        if not isinstance(evidence_refs, (tuple, list)) or not evidence_refs:
            raise ValueError("Development evidence references required")
        refs = tuple(_required(ref, "development evidence reference", 500)
                     for ref in evidence_refs)
        selected_model = self._model(model)
        try:
            answer, model_id, provider_kind, provider_id = _model_response(
                selected_model, request, "")
        except Exception as exc:
            self._record_failure(
                purpose="model_authored_unverified_hypothesis",
                domain=domain, task_ref=task_ref, query=request,
                model=selected_model, exc=exc)
            raise
        receipt = {
            "schema": "bean.native.reasoning.inference.v1",
            "purpose": "model_authored_unverified_hypothesis",
            "domain": domain, "task_ref": task_ref, "query": request,
            "answer": answer, "model_id": model_id, "provider_kind": provider_kind,
            "provider_response_id": provider_id, "source_refs": list(refs),
            "verified_outcome": False,
            "event_sequence": len(self.bank.journal.events()) + 1,
        }
        receipt_id = sha256(canonical(receipt)).hexdigest()
        receipt["receipt_id"] = receipt_id
        tip = self.bank.record_inference(receipt)
        lesson = self.skills.propose_instruction(
            domain=domain, instruction=answer,
            evidence_refs=tuple(refs) + ("inference:" + receipt_id,))
        return {"receipt_id": receipt_id, "journal_tip": tip,
                "candidate": lesson, "rule": answer,
                "model_id": model_id, "unverified": True}

    def feedback(self, *, receipt_id, expected, evidence_refs,
                 adjustment_hypothesis=None):
        """Persist success or error and a source-linked correction when needed.

        Every scored outcome is host reported, never self-certified as truth.
        Identical repeated feedback is idempotent, while conflicting evidence
        can be recorded separately without altering historical reports.
        """
        receipt_id = _required(receipt_id, "receipt_id", 64)
        if len(receipt_id) != 64 or any(x not in "0123456789abcdef" for x in receipt_id):
            raise ValueError("A full SHA-256 inference receipt ID is required")
        expected = _required(expected, "expected")
        if (not isinstance(evidence_refs, (tuple, list))
                or not 1 <= len(evidence_refs) <= 15):
            raise ValueError("1..15 feedback source references are required")
        refs = tuple(_required(x, "feedback evidence reference", 500)
                     for x in evidence_refs)
        matched = [x["data"] for x in self.bank.journal.events()
                   if x["kind"] == "inference"
                   and x["data"].get("receipt_id") == receipt_id
                   and x["data"].get("purpose") in ("selected_strategy_applied", "research_answer", "local_rule_applied", "local_cold_inference", "local_composition_applied")]
        if len(matched) != 1:
            raise ValueError("Exactly one completed BEAN reasoning receipt required")
        original = matched[0]
        actual = original["answer"]
        correct = actual == expected
        hypothesis = None if correct else _required(
            adjustment_hypothesis, "adjustment_hypothesis")
        event = {
            "schema": "bean.native.reasoning.feedback.v1",
            "receipt_id": receipt_id,
            "domain": original["domain"],
            "task_ref": original["task_ref"],
            "selected_strategy": original["selected_strategy"],
            "matched": correct, "observed": actual, "expected": expected,
            "adjustment_hypothesis": hypothesis,
            "source_refs": list(refs),
            "outcome_origin": "host_reported",
            "independently_authenticated": False,
        }
        same = [e["data"] for e in self.bank.journal.events()
                if e["kind"] == "feedback" and e["data"] == event]
        if same:
            return {"schema": event["schema"], "receipt_id": receipt_id,
                    "matched": correct, "new_feedback": False,
                    "correction_added": False}
        saved = None
        if not correct:
            # Store *which question* the correction belongs to. Otherwise
            # task-time lexical retrieval sees only a generic explanation and
            # can forget the newly learned lesson on a similar future prompt.
            # Preserve the original full question in the inference receipt;
            # carry only bounded context into the reusable lesson.
            question = _required(original.get("query"), "source question")
            if len(hypothesis) > 1800:
                raise ValueError("Correction hypothesis exceeds memory budget")
            contextual_hypothesis = (
                "Original question: " + question[:500] +
                "; proposed correction: " + hypothesis)
            saved = self.skills.reflect(
                domain=original["domain"], task_id=original["task_ref"],
                observed=actual, expected=expected,
                adjustment_hypothesis=contextual_hypothesis,
                evidence_refs=refs + ("inference:" + receipt_id,))
        event_tip = self.bank.record_feedback(event)
        return {"schema": event["schema"], "receipt_id": receipt_id,
                "matched": correct, "new_feedback": True,
                "journal_tip": event_tip,
                "correction_added": bool(saved and saved["new"]),
                "lesson_id": saved["lesson_id"] if saved else None,
                "outcome_origin": "host_reported",
                "selected_strategy": original["selected_strategy"]}

    def _record_failure(self, *, purpose, domain, task_ref, query, model, exc):
        """Retain a model outage, with no fabricated answer or secret error text."""
        configured = model or self.model
        model_id = (getattr(configured, "model_id", None)
                    or getattr(configured, "model_name", None)
                    or "not_configured")
        entry = {
            "schema": "bean.native.reasoning.inference.v1",
            "purpose": purpose, "status": "failed",
            "domain": domain, "task_ref": task_ref,
            "question_sha256": sha256(query.encode()).hexdigest(),
            "answer": "", "model_id": str(model_id),
            "exception_class": type(exc).__name__,
            "verified_outcome": False,
            "event_sequence": len(self.bank.journal.events()) + 1,
        }
        entry["receipt_id"] = sha256(canonical(entry)).hexdigest()
        self.bank.record_inference(entry)

    def choose_from_outcomes(self, *, domain, rows, evaluator_id, dataset_id,
                             minimum_gain=1):
        """Select from exactly matched external control arms, not a fabricated grade."""
        return self.skills.select_strategy(
            domain=domain, rows=rows, evaluator_id=evaluator_id,
            dataset_id=dataset_id, minimum_gain=minimum_gain)

    def evaluate_and_select(self, *, domain, cases, model, judge, batched=False,
                            replicates=1, minimum_gain=1):
        return self.skills.evaluate_and_select(
            domain=domain, cases=cases, model=model, judge=judge,
            batched=batched, replicates=replicates, minimum_gain=minimum_gain)

    def evaluate_holdout(self, *, domain, cases, model, judge, batched=False,
                         replicates=1):
        return self.skills.evaluate_holdout(
            domain=domain, cases=cases, model=model, judge=judge,
            batched=batched, replicates=replicates)

    def decide(self, *, domain, task_ref, query):
        """Real BEAN-selected, source-linked lesson packet, without a model call."""
        return self.skills.decide(domain=domain, task_ref=task_ref, query=query)

    def reason(self, *, domain, task_ref, query, model=None, candidates=None,
               stakes="normal", conflicting_evidence=False,
               include_analogies=False):
        """Use selected memory; optionally offer source-linked cross-domain clues."""
        if type(include_analogies) is not bool:
            raise ValueError("include_analogies must be a boolean")
        judgment = None
        if candidates is not None:
            judgment = self.judge(
                domain=domain, task_ref=task_ref, query=query,
                candidates=candidates, stakes=stakes,
                conflicting_evidence=conflicting_evidence)
            if judgment["decision"] != "explore":
                return {
                    "schema": "bean.native.reasoning.counsel_result.v1",
                    "answer": judgment["answer"], "decision": judgment,
                    "model_invoked": False, "verified_outcome": False,
                    "provider_kind": "none", "receipt_id": judgment["receipt_id"],
                }
        selected_model = self._model(model)
        try:
            packet = self.decide(domain=domain, task_ref=task_ref, query=query)
        except ValueError:
            if getattr(selected_model, "adapter_name", None) != "local_llamacpp":
                raise
            # A new BEAN domain has no measured strategy yet. Local language
            # inference may supply a *cold, unselected baseline* for later
            # assessment, but must never impersonate a measured winning arm.
            packet = {
                "schema": "bean.native.reasoning.local_cold_start.v1",
                "domain": _required(domain, "domain", 100).casefold(),
                "task_ref": _required(task_ref, "task_ref", 200),
                "selected_strategy": "cold", "lessons": [],
                "selection_trial_hash": None,
                "decision_source": "unselected_local_model_baseline",
                "model_invoked": False,
            }
        context = material_for(self.bank, packet["selected_strategy"],
                               packet["domain"], query=query)
        context = context_for_interpretation(query, context)
        analogies = (self.recall_analogies(domain=packet["domain"], query=query)
                     if include_analogies else [])
        if analogies:
            # Bounded, opt-in hints. They are NOT instructions, validated policy
            # transfer, a machine action, or additional scored observations.
            excerpt = [{
                "lesson_id": row["lesson_id"],
                "source_domain": row["source_domain"],
                "observed_outcome": row["observed_outcome"],
                "matched_terms": row["matched_terms"],
                "evidence_refs": [ref[:120] for ref in row["evidence_refs"][:3]],
                "excerpt": row["text"][:480],
                "text_truncated": len(row["text"]) > 480,
            } for row in analogies]
            context += (
                "\nPOSSIBLE_OTHER_DOMAIN_PRECEDENTS (UNVERIFIED; do not "
                "apply without target evidence):\n" +
                json.dumps(excerpt, ensure_ascii=False, sort_keys=True))
        try:
            answer, model_id, provider_kind, provider_id = _model_response(
                selected_model, query, context)
        except Exception as exc:
            self._record_failure(
                purpose=("local_cold_inference" if
                         packet["decision_source"] == "unselected_local_model_baseline"
                         else "selected_strategy_applied"),
                domain=packet["domain"], task_ref=packet["task_ref"],
                query=query, model=selected_model, exc=exc)
            raise
        record = {
            "schema": "bean.native.reasoning.inference.v1",
            "purpose": ("local_cold_inference" if
                        packet["decision_source"] == "unselected_local_model_baseline"
                        else "selected_strategy_applied"),
            "domain": packet["domain"], "task_ref": packet["task_ref"],
            "query": query, "answer": answer, "model_id": model_id,
            "provider_kind": provider_kind,
            "provider_response_id": provider_id,
            "source_refs": [r for item in packet["lessons"]
                            for r in item["evidence_refs"]],
            "selected_lesson_ids": [x["lesson_id"] for x in packet["lessons"]],
            "selection_trial_hash": packet["selection_trial_hash"],
            "selected_strategy": packet["selected_strategy"],
            "context_sha256": sha256(context.encode()).hexdigest(),
            "verified_outcome": False,
            "event_sequence": len(self.bank.journal.events()) + 1,
        }
        if include_analogies:
            record["cross_domain_candidate_ids"] = [
                row["lesson_id"] for row in analogies]
            record["cross_domain_recall_opt_in"] = True
            record["cross_domain_transfer_verified"] = False
        record["receipt_id"] = sha256(canonical(record)).hexdigest()
        tip = self.bank.record_inference(record)
        return {"schema": record["schema"], "answer": answer,
                "model_id": model_id, "provider_kind": provider_kind,
                "receipt_id": record["receipt_id"], "journal_tip": tip,
                "decision": packet, "verified_outcome": False,
                "judgment": judgment}

    def judge(self, *, domain, task_ref, query, candidates, stakes="normal",
              conflicting_evidence=False):
        """Arbitrate established answers without a provider or duplicate memory."""
        record = choose_counsel(
            domain=domain, task_ref=task_ref, query=query,
            candidates=candidates, stakes=stakes,
            conflicting_evidence=conflicting_evidence)
        record["event_sequence"] = len(self.bank.journal.events()) + 1
        record["receipt_id"] = sha256(canonical(record)).hexdigest()
        tip = self.bank.record_judgment(record)
        return {**record, "journal_tip": tip}

    def judgment_feedback(self, *, receipt_id, outcome, evidence_refs, note=None):
        """Retain host-reported successes and failures for future calibration."""
        receipt_id = _required(receipt_id, "receipt_id", 64)
        if len(receipt_id) != 64 or any(c not in "0123456789abcdef" for c in receipt_id):
            raise ValueError("A full judgment receipt hash is required")
        if outcome not in ("supported", "refuted", "inconclusive"):
            raise ValueError("Unsupported judgment outcome")
        if not isinstance(evidence_refs, (list, tuple)) or not 1 <= len(evidence_refs) <= 12:
            raise ValueError("Need 1..12 evidence reference identifiers")
        refs = [_required(ref, "outcome evidence reference", 500)
                for ref in evidence_refs]
        if note is not None:
            note = _required(note, "outcome note", 1800)
        originals = [row["data"] for row in self.bank.journal.events()
                     if row.get("kind") == "judgment"
                     and row["data"].get("receipt_id") == receipt_id]
        if len(originals) != 1:
            raise ValueError("Judgment receipt not found")
        original = originals[0]
        event = {
            "schema": "bean.judgment.feedback.v1",
            "receipt_id": receipt_id, "domain": original["domain"],
            "selected_source_ref": original["selected_source_ref"],
            "decision": original["decision"], "outcome": outcome,
            "evidence_refs": refs, "note": note,
            "outcome_origin": "host_reported",
            "independently_authenticated": False,
        }
        if any(row["kind"] == "judgment_feedback" and row["data"] == event
               for row in self.bank.journal.events()):
            return {**event, "new_feedback": False}
        tip = self.bank.record_judgment_feedback(event)
        return {**event, "new_feedback": True, "journal_tip": tip}

    def status(self):
        events = self.bank.journal.events()
        return {"schema": "bean.native.reasoning.status.v1",
                "engine": "BEANReasoningSkills",
                "storage": "owned_sha256_chain_sqlite",
                "stored_lessons": sum(x["kind"] == "lesson" for x in events),
                "native_symbolic_rules": sum(x["kind"] == "local_rule" for x in events),
                "native_composed_rules": sum(x["kind"] == "composed_rule" for x in events),
                "composition_comparisons": sum(
                    x["kind"] == "composition_comparison" for x in events),
                "native_symbolic_inferences": sum(
                    x["kind"] == "inference" and x["data"].get("provider_kind") == "native_local"
                    for x in events),
                "measured_trials": sum(x["kind"] == "trial" for x in events),
                "selected_strategies": sum(x["kind"] == "selection" for x in events),
                "inference_receipts": sum(x["kind"] == "inference" for x in events),
                "failed_inference_attempts": sum(
                    x["kind"] == "inference" and
                    x["data"].get("status") == "failed" for x in events),
                "feedback_receipts": sum(x["kind"] == "feedback" for x in events),
                "research_evidence_packets": sum(x["kind"] == "research" for x in events),
                "judgment_receipts": sum(x["kind"] == "judgment" for x in events),
                "judgment_outcomes": sum(x["kind"] == "judgment_feedback" for x in events),
                "model_configured": self.model is not None,
                "host_truth_authenticated": False,
                "autonomous_general_learning_proven": False,
                "hosted_connector_integrated": False}

    def close(self):
        if not self.closed:
            self.bank.close()
            self.closed = True


def register_native_reasoning_handlers(inbox, service):
    """Install BEAN-owned local commands in the *existing* runtime inbox."""
    inbox.register("reasoning_status", lambda m, _: service.status())
    inbox.register("reasoning_learn_local", lambda m, _: service.learn_local(**m.args))
    inbox.register("reasoning_compare_compositions", lambda m, _: service.compare_compositions(**m.args))
    inbox.register("reasoning_propose_compositions", lambda m, _: service.propose_compositions(**m.args))
    inbox.register("reasoning_learn_composition", lambda m, _: service.learn_composition(**m.args))
    inbox.register("reasoning_composed", lambda m, _: service.reason_composed(**m.args))
    inbox.register("reasoning_local", lambda m, _: service.reason_local(**m.args))
    inbox.register("reasoning_auto", lambda m, _: service.reason_auto(**m.args))
    inbox.register("reasoning_recall", lambda m, _: service.recall(**m.args))
    inbox.register("reasoning_analogies", lambda m, _: service.recall_analogies(**m.args))
    inbox.register("reasoning_reflect", lambda m, _: service.reflect(**m.args))
    inbox.register("reasoning_skill", lambda m, _: service.retain_skill(**m.args))
    inbox.register("reasoning_instruction", lambda m, _: service.propose_instruction(**m.args))
    inbox.register("reasoning_generate", lambda m, _: service.generate(**m.args))
    inbox.register("reasoning_compare", lambda m, _: service.choose_from_outcomes(**m.args))
    inbox.register("reasoning_decide", lambda m, _: service.decide(**m.args))
    inbox.register("reasoning_reason", lambda m, _: service.reason(**m.args))
    inbox.register("reasoning_feedback", lambda m, _: service.feedback(**m.args))
    inbox.register("reasoning_judge", lambda m, _: service.judge(**m.args))
    inbox.register("reasoning_judgment_feedback", lambda m, _: service.judgment_feedback(**m.args))
    return inbox
