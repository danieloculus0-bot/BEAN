"""BEAN's CPU-only active hypothesis induction for bounded numeric controls.

The learner generates its own candidate rules from a fixed transparent grammar,
chooses informative probes, measures actual reward for each available action,
and may abstain. No expert candidate, correct sensor, action mapping or target
answers are supplied. Open-ended concept invention is NOT implemented.
"""
from __future__ import annotations
from hashlib import sha256
from itertools import combinations
import json
import math
import random

SCHEMA = "bean.native.active_hypothesis.v1"
ACTIONS = (-1, 0, 1)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _vector(value, *, dimensions=None):
    if not isinstance(value, (list, tuple)) or not 2 <= len(value) <= 8:
        raise ValueError("Expected 2..8 numeric sensor channels")
    if dimensions is not None and len(value) != dimensions:
        raise ValueError("Sensor layout changed within a task")
    if not all(_number(x) and abs(x) <= 100000 for x in value):
        raise ValueError("Sensors must be bounded finite numbers")
    return tuple(float(x) for x in value)


def _sensor_fingerprint(value):
    """Stable fingerprint for a complete, validated numeric observation."""
    state = _vector(value)
    return sha256(json.dumps(
        state, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def generate(dimensions, *, include_products=False):
    """Compose candidate actions from channels, differences and constants."""
    if type(dimensions) is not int or not 2 <= dimensions <= 8:
        raise ValueError("Unsupported channel count")
    if type(include_products) is not bool:
        raise ValueError("include_products must be boolean")
    candidates = []
    for i in range(dimensions):
        for polarity in (-1, 1):
            candidates.append({"kind": "channel", "lhs": i, "rhs": None,
                               "polarity": polarity})
    for a, b in combinations(range(dimensions), 2):
        for polarity in (-1, 1):
            candidates.append({"kind": "difference", "lhs": a, "rhs": b,
                               "polarity": polarity})
    if include_products:
        # A generic pairwise composition, activated by a measured model
        # failure in a subsequent task rather than by a task-family label.
        for a, b in combinations(range(dimensions), 2):
            for polarity in (-1, 1):
                candidates.append({"kind": "product", "lhs": a, "rhs": b,
                                   "polarity": polarity})
    for constant in ACTIONS:
        candidates.append({"kind": "constant", "lhs": None, "rhs": None,
                           "polarity": constant})
    return candidates


ABSTRACTION_LEVELS = (
    ("exact", ("kind", "lhs", "rhs", "polarity")),
    ("kind_operands", ("kind", "lhs", "rhs")),
    ("kind", ("kind",)),
)


def abstraction_persistence(history, *, threshold=0.75, min_transitions=2):
    """Measure which description of past accepted rules actually persisted.

    ``history`` is BEAN's own chronological sequence of selected rules from
    one revision lineage (``None`` for an abstention). For each abstraction
    level, persistence is the Laplace-smoothed fraction of consecutive
    accepted rules that agreed at that level. The most specific level that
    reaches ``threshold`` with at least ``min_transitions`` comparisons is
    returned. Nothing about task families is supplied: if only the exact
    rule recurs, ``exact`` wins; if only the rule's form recurs, ``kind``
    wins; with too little history, no level is claimed.
    """
    if not isinstance(history, (list, tuple)):
        raise ValueError("Lineage history must be a sequence")
    accepted = [rule for rule in history if rule is not None]
    if any(type(rule) is not dict for rule in accepted):
        raise ValueError("Lineage history must contain rules or None")
    transitions = max(0, len(accepted) - 1)
    persistence = {}
    for name, fields in ABSTRACTION_LEVELS:
        matches = sum(
            all(accepted[i].get(f) == accepted[i + 1].get(f) for f in fields)
            for i in range(transitions))
        persistence[name] = (matches + 1) / (transitions + 2)
    level = None
    if transitions >= min_transitions:
        for name, _ in ABSTRACTION_LEVELS:
            if persistence[name] >= threshold:
                level = name
                break
    return {
        "level": level,
        "persistence": persistence,
        "transitions": transitions,
        "accepted_rules": len(accepted),
        "reference_rule": accepted[-1] if accepted else None,
        "threshold": threshold,
        "min_transitions": min_transitions,
    }


def focus_rules_for(level, reference, rules):
    """Grammar rules that share ``reference``'s description at ``level``."""
    fields = dict(ABSTRACTION_LEVELS).get(level)
    if fields is None or reference is None:
        return []
    return [rule for rule in rules
            if all(rule.get(f) == reference.get(f) for f in fields)]


def act(rule, state):
    if rule["kind"] == "constant":
        return rule["polarity"]
    score = state[rule["lhs"]]
    if rule["kind"] == "difference":
        score -= state[rule["rhs"]]
    elif rule["kind"] == "product":
        score *= state[rule["rhs"]]
    elif rule["kind"] != "channel":
        raise ValueError("Unrecognized hypothesis kind")
    score *= rule["polarity"]
    return 1 if score > 0 else (-1 if score < 0 else 0)


def _entropy(actions):
    counts = [actions.count(value) for value in ACTIONS]
    length = len(actions)
    return 1 - sum((c / length) ** 2 for c in counts)


def discover(*, probe_ids, observe, reward, budget=12, method="disagreement",
             seed=0, tolerance=0.12, min_gap=0.08,
             validation_probe_ids=None, include_products=False,
             prior_rule=None, focus_rules=None):
    """Choose and execute bounded resettable paired-intervention experiments.

    observe(probe_id) exposes ONLY the sensor vector. reward(probe_id, action)
    is a *real* host simulation or observation callback for that action;
    each action is evaluated on the same resettable case. Neither callback
    may expose the withheld mapping or blind outcomes.

    The passive comparator uses identical actions and number of probes.
    Optional disjoint validation cases are evaluated only AFTER hypothesis
    selection, so they cannot influence the fitted candidate or probe order.
    Validation is an evidence gate, not a final independent blind benchmark.
    """
    if (not isinstance(probe_ids, (tuple, list)) or
            not 3 <= len(probe_ids) <= 96 or
            not all(isinstance(x, str) and 0 < len(x) <= 128
                    for x in probe_ids) or len(set(probe_ids)) != len(probe_ids)):
        raise ValueError("Require 3..96 unique bounded probe identifiers")
    if validation_probe_ids is not None:
        if (not isinstance(validation_probe_ids, (tuple, list)) or
                not 3 <= len(validation_probe_ids) <= 32 or
                any(not isinstance(pid, str) or not 0 < len(pid) <= 128
                    for pid in validation_probe_ids) or
                len(set(validation_probe_ids)) != len(validation_probe_ids) or
                set(validation_probe_ids) & set(probe_ids)):
            raise ValueError("Require 3..32 unique unseen validation probe IDs")
    if not callable(observe) or not callable(reward):
        raise ValueError("Live observation and reward callbacks required")
    if type(budget) is not int or not 1 <= budget <= 16 or budget > len(probe_ids):
        raise ValueError("Probe budget must be 1..16 and within pool size")
    if method not in ("disagreement", "passive"):
        raise ValueError("Unknown probe strategy")
    if not all(_number(v) and v >= 0 for v in (tolerance, min_gap)):
        raise ValueError("Nonnegative finite decision thresholds required")
    views = {pid: _vector(observe(pid)) for pid in probe_ids}
    n = len(next(iter(views.values())))
    if any(len(v) != n for v in views.values()):
        raise ValueError("Sensor vectors changed length")
    # Distinct IDs do not make duplicated sensor states independent probes.
    # Reject the full training pool before any reward evaluations so a
    # relabelled observation cannot inflate support for a hypothesis.
    if len(set(views.values())) != len(views):
        raise ValueError("Training requires distinct training sensor states")
    validation_views = {}
    if validation_probe_ids is not None:
        # IDs alone do not prove independent validation: a host may relabel
        # a previously observed state. Collect withheld observations before
        # reward probes, without exposing them to candidate selection.
        validation_views = {
            pid: _vector(observe(pid), dimensions=n)
            for pid in validation_probe_ids
        }
        training_states = set(views.values())
        validation_states = list(validation_views.values())
        if (len(set(validation_states)) != len(validation_states)
                or any(state in training_states for state in validation_states)):
            raise ValueError(
                "Validation requires sensor states unseen in training and "
                "distinct within validation")
    rules = generate(n, include_products=include_products)
    if prior_rule is not None:
        if (method != "disagreement" or type(prior_rule) is not dict
                or prior_rule not in rules):
            raise ValueError("Prior must be a known grammar rule for active revision")
    prior_index = rules.index(prior_rule) if prior_rule is not None else None
    focus_set = None
    if focus_rules is not None:
        # A focus is a retained *abstraction* (a subset of the same grammar),
        # not an answer. It changes which probes are informative and breaks
        # exact training ties; it never adds reward calls or bypasses the
        # tolerance, gap or fresh-validation gates.
        if (method != "disagreement" or prior_rule is not None
                or not isinstance(focus_rules, (list, tuple))
                or not 1 <= len(focus_rules) <= len(rules)
                or any(type(rule) is not dict or rule not in rules
                       for rule in focus_rules)):
            raise ValueError(
                "Focus must be a nonempty subset of known grammar rules "
                "for active search without a concrete prior")
        focus_set = {rules.index(rule) for rule in focus_rules}
    focused_probes = 0
    losses = [0.0] * len(rules)
    remaining = list(probe_ids)
    rng = random.Random(seed)
    records = []
    for index in range(budget):
        best = min(losses)
        # Do not explore candidates already disproven by several probes.
        considered = [i for i, loss in enumerate(losses)
                      if loss - best <= max(0.9, 0.3 * (index + 1))]
        focused = []
        if focus_set is not None and min(
                losses[i] for i in focus_set) <= best + 1e-12:
            # The retained abstraction stays active only while it remains
            # consistent with the fresh evidence: once every focused rule is
            # strictly worse than some outside rule, it is abandoned here.
            focused = [i for i in considered if i in focus_set]
        if method == "disagreement" and focused:
            # Discriminate first among hypotheses sharing the retained
            # abstraction. Once fresh losses push every focused rule out of
            # the considered pool, sampling reverts to generic disagreement,
            # so a stale abstraction is abandoned by evidence, not by fiat.
            focused_probes += 1
            chosen = max(remaining, key=lambda pid: (
                _entropy([act(rules[i], views[pid]) for i in focused]),
                _entropy([act(rules[i], views[pid]) for i in considered]),
                -remaining.index(pid)))
        elif method == "disagreement":
            # A prior guides targeted falsification only when feedback is
            # scarce. At standard budgets, revert to generic disagreement
            # sampling so a wrong prior cannot steer evidence collection away
            # from a genuinely changed policy.
            if prior_index is None or budget > 6:
                chosen = max(remaining, key=lambda pid:
                             (_entropy([act(rules[i], views[pid])
                                        for i in considered]), -remaining.index(pid)))
            else:
                # Spend scarce feedback on cases that can falsify the
                # *retrieved* hypothesis, not just reduce generic entropy.
                # Fresh measured losses can still reject the prior.
                chosen = max(remaining, key=lambda pid: (
                    sum(act(rules[i], views[pid]) != act(prior_rule, views[pid])
                        for i in considered),
                    _entropy([act(rules[i], views[pid]) for i in considered]),
                    -remaining.index(pid)))
        else:
            chosen = remaining[rng.randrange(len(remaining))]
        remaining.remove(chosen)
        outcomes = []
        for action in ACTIONS:
            measurement = reward(chosen, action)
            if not _number(measurement):
                raise ValueError("Non-finite or invalid real reward")
            outcomes.append(float(measurement))
        optimal = max(outcomes)
        for i, rule in enumerate(rules):
            prediction = act(rule, views[chosen])
            losses[i] += optimal - outcomes[ACTIONS.index(prediction)]
        records.append({
            "probe_id": chosen, "sensors": views[chosen],
            "rewards_by_action": list(zip(ACTIONS, outcomes)),
            "candidate_pool_size": len(considered),
            "informational_split": round(_entropy(
                [act(rules[i], views[chosen]) for i in considered]), 8),
        })
    order = sorted(range(len(rules)), key=lambda i: (losses[i], i))
    first, second = order[:2]
    gap = losses[second] - losses[first]
    selected = (rules[first] if
                losses[first] / budget <= tolerance and gap / budget >= min_gap
                else None)
    focus_tie = False
    if selected is None and focus_set is not None:
        # Among rules that fit the fresh evidence EQUALLY well overall, prefer
        # the uniquely best one inside the retained abstraction. Same
        # tolerance and gap thresholds apply within the focus.
        ranked = sorted(focus_set, key=lambda i: (losses[i], i))
        lead = ranked[0]
        inner_gap = (losses[ranked[1]] - losses[lead] if len(ranked) > 1
                     else float(budget))
        if (abs(losses[lead] - losses[first]) <= 1e-12
                and losses[lead] / budget <= tolerance
                and inner_gap / budget >= min_gap):
            selected = rules[lead]
            focus_tie = True
    prior_tie = False
    # When fresh observations alone cannot distinguish equivalent models,
    # retain a proven ancestral candidate *only provisionally*. A separate
    # fresh validation pool must approve it; without validation abstain.
    if (selected is None and prior_index is not None
            and validation_probe_ids is not None
            and losses[prior_index] / budget <= tolerance
            and abs(losses[prior_index] - losses[first]) <= 1e-12):
        selected = prior_rule
        prior_tie = True
    validation = None
    failure_reason = None if selected else "insufficient_evidence_or_model_mismatch"
    if validation_probe_ids is not None:
        validation_records = []
        for pid in validation_probe_ids:
            sensors = validation_views[pid]
            scores = []
            for action in ACTIONS:
                measurement = reward(pid, action)
                if not _number(measurement):
                    raise ValueError("Non-finite or invalid validation reward")
                scores.append(float(measurement))
            prediction = act(selected, sensors) if selected is not None else None
            regret = (max(scores) - scores[ACTIONS.index(prediction)]
                      if prediction is not None else None)
            validation_records.append({
                "probe_id": pid, "sensors": sensors,
                "rewards_by_action": list(zip(ACTIONS, scores)),
                "predicted_action": prediction, "regret": regret,
            })
        average_regret = (sum(row["regret"] for row in validation_records) /
                          len(validation_records) if selected is not None else None)
        passed = (average_regret <= tolerance if average_regret is not None
                  else False)
        validation = {
            "probe_ids": list(validation_probe_ids),
            "records": validation_records,
            "mean_regret": average_regret,
            "tolerance": tolerance,
            "passed": passed,
            "measured_by": "host_reward_callback",
            "independently_authenticated": False,
            "used_for_candidate_generation": False,
            "separate_from_final_blind_evaluation": True,
        }
        if selected is not None and not passed:
            selected = None
            failure_reason = "fresh_validation_regret_exceeded_tolerance"
    result = {
        "schema": SCHEMA, "method": method, "grammar": (
            "signed_sensor", "signed_sensor_difference", "constant_action") + (
            ("signed_sensor_product",) if include_products else ()),
        "hypothesis_grammar_expanded": include_products,
        "hypotheses_generated": len(rules),
        "candidate_source": ("retained_prior_plus_local_search"
                             if prior_index is not None else "local_compositional_search"),
        "correct_sensor_or_policy_supplied": prior_index is not None,
        "prior_rule_used_during_learning": prior_index is not None,
        "prior_guided_probe_selection": prior_index is not None and budget <= 6,
        "prior_rule_selected_at_training_tie": prior_tie,
        "probe_selection": ("prior_rule_falsification"
                            if prior_index is not None and budget <= 6 else
                            "candidate_action_disagreement" if method == "disagreement"
                            else "random_without_replacement"),
        "probes_used": budget, "reward_calls": budget * len(ACTIONS),
        # All candidate sensors are observed before reward probes are chosen.
        # Retain the entire observed pool so later revisions cannot recycle
        # unrewarded observations and mislabel them as fresh evidence.
        "observed_probe_ids": (list(probe_ids) +
                               (list(validation_probe_ids)
                                if validation_probe_ids is not None else [])),
        # Every observation, not only rewarded probes, is fingerprinted so
        # later revisions can reject the same sensor state under a new ID.
        # This is a local evidence identity check, not a claim that two
        # distinct states are statistically independent.
        "observed_sensor_fingerprints": {
            pid: _sensor_fingerprint(state)
            for pid, state in (*views.items(), *validation_views.items())
        },
        "sensor_fingerprint_coverage": "all_observed_probe_ids",
        "sensor_observations": len(views) + (
            len(validation_probe_ids) if validation_probe_ids is not None else 0),
        "records": records,
        "best_rule": rules[first], "best_loss_per_probe": losses[first] / budget,
        "second_best_gap_per_probe": gap / budget,
        "selected_rule": selected,
        "status": "provisional_rule" if selected else "abstain",
        "failure_reason": failure_reason,
        "blind_cases_used": False,
        "truth_oracle_used": False,
    }
    if focus_set is not None:
        # Only present when a focus was supplied, so legacy receipts and
        # their evidence hashes are unchanged.
        result.update({
            "candidate_source": "retained_abstraction_plus_local_search",
            "abstraction_focus_size": len(focus_set),
            "abstraction_focused_probes": focused_probes,
            "abstraction_selected_at_training_tie": focus_tie,
            "probe_selection": "abstraction_focus_then_disagreement",
        })
    if validation is not None:
        result["validation"] = validation
        result["reward_calls"] += len(validation_probe_ids) * len(ACTIONS)
    result["evidence_sha256"] = sha256(json.dumps(
        result, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode()).hexdigest()
    return result
