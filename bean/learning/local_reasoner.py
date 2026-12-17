"""BEAN's own CPU-only hypothesis induction and reasoning over small rule families.

Not an LLM or a claim of open-domain intelligence. BEAN proposes candidate
procedures, falsifies them against observed examples, retains a unique surviving
rule in its existing SHA ledger, and applies it to unseen cases after restart.
Unsupported/ambiguous questions cause abstention, NOT guessed answers or a
silent external API call. No nonstandard packages, network or GPU required.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re

from bean.optimization.autodev import canonical

VERSION = "bean.native.symbolic.v1"
TAG = re.compile(r"(?<![a-zA-Z0-9])([A-Z])([0-9])(?![a-zA-Z0-9])")
GAUGE = re.compile(r"(?<![a-zA-Z0-9])([A-Z])=(-?[0-9]+)(?![a-zA-Z0-9])")
OPS = {
    "tags": ("digit_desc", "digit_asc", "letter_asc", "letter_desc"),
    "gauge": ("median", "minimum", "maximum"),
}


def _text(value, name, limit=1000):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError(name + " must be bounded nonempty text")
    return value.strip()


def _parse(question):
    q = _text(question, "question")
    # Three distinct labels and numbers, not an arbitrary comma sequence.
    gauges = [(m.group(1), int(m.group(2))) for m in GAUGE.finditer(q)]
    tags = [(m.group(1), int(m.group(2))) for m in TAG.finditer(q)]
    def valid(items):
        return (len(items) >= 3 and len(items) <= 8
                and len({x[0] for x in items}) == len(items)
                and len({x[1] for x in items}) == len(items))
    if valid(gauges) and not valid(tags):
        return "gauge", gauges
    if valid(tags) and not valid(gauges):
        return "tags", tags
    return None, []


def _solve(grammar, values, operation):
    if grammar == "tags":
        if operation == "digit_desc":
            ordered = sorted(values, key=lambda x: -x[1])
        elif operation == "digit_asc":
            ordered = sorted(values, key=lambda x: x[1])
        elif operation == "letter_asc":
            ordered = sorted(values, key=lambda x: x[0])
        elif operation == "letter_desc":
            ordered = sorted(values, key=lambda x: x[0], reverse=True)
        else:
            raise ValueError("Unknown numeric-tag rule")
        return "".join(x[0] for x in ordered)
    if grammar == "gauge":
        ordered = sorted(values, key=lambda x: x[1])
        if operation == "minimum":
            return ordered[0][0]
        if operation == "median":
            return ordered[len(ordered)//2][0] if len(ordered) % 2 else None
        if operation == "maximum":
            return ordered[-1][0]
    raise ValueError("Unknown rule or unsupported even-sized median")


def _agreements(grammar, operation, observations):
    """Per applicable labelled observation, in order: True if the operation agrees.

    An operation that is *inapplicable* to an observation (even-sized median)
    is neither supported nor refuted by it.
    """
    out = []
    for row in observations:
        predicted = _solve(grammar, row["values"], operation)
        if predicted is not None:
            out.append(predicted == row["expected"])
    return out


def _consistent(grammar, operation, observations):
    """Strict single-label rule: no host-labelled observation contradicts the operation."""
    return all(_agreements(grammar, operation, observations))


def _refuted(grammar, operation, observations, k):
    """Sustained contradiction: >= k contradictions among the last 2k-1 applicable outcomes.

    k=1 reproduces the strict rule. k>=2 means one stray (possibly false) host
    label cannot silence a rule that experience otherwise supports - the
    Dec 4 benchmark recorded that a single corrupted label made BEAN abstain on
    every later question. A real change in the world still refutes after k
    consistent contradictions.
    """
    if k == 1:
        return not _consistent(grammar, operation, observations)
    window = _agreements(grammar, operation, observations)[-(2 * k - 1):]
    return sum(not ok for ok in window) >= k


def _survives(grammar, operation, observations, k):
    """May this operation answer or be (re)learned? No contradiction in its recent window.

    k=1: never contradicted at all (strict). k>=2: no contradiction among the last
    2k-1 applicable outcomes, so an old false label ages out instead of blocking
    revision forever.
    """
    if k == 1:
        return _consistent(grammar, operation, observations)
    return all(_agreements(grammar, operation, observations)[-(2 * k - 1):])


class LocalReasoner:
    """A deterministic local experimental reasoner sharing Core ExperienceBank."""

    def __init__(self, bank, *, refute_after=2):
        if type(refute_after) is not int or not 1 <= refute_after <= 10:
            raise ValueError("refute_after must be 1..10")
        self.bank = bank
        self.k = refute_after

    def labeled_observations(self, domain, grammar, events=None):
        """Host-labelled outcomes for questions of this domain and grammar.

        Joins every retained feedback event to its original inference receipt.
        Both matched and mismatched reports are experience. Labels remain host
        attestations, never independently authenticated truth.
        """
        events = self.bank.journal.events() if events is None else events
        inferences = {e["data"]["receipt_id"]: e["data"] for e in events
                      if e["kind"] == "inference"
                      and isinstance(e["data"].get("receipt_id"), str)}
        rows = []
        for e in events:
            if e["kind"] != "feedback":
                continue
            data = e["data"]
            source = inferences.get(data.get("receipt_id"))
            if source is None or source.get("domain") != domain:
                continue
            try:
                parsed_grammar, values = _parse(source.get("query"))
            except ValueError:
                continue
            if parsed_grammar != grammar or not isinstance(data.get("expected"), str):
                continue
            rows.append({"question": source["query"], "values": values,
                         "expected": data["expected"].strip(),
                         "matched": data.get("matched"),
                         "inference_receipt_id": data["receipt_id"]})
        return rows

    def revise(self, *, domain, grammar):
        """Re-induce a rule after host experience has refuted every retained one.

        Uses the same closed hypothesis grammar and uniqueness discipline as
        learn(): at least three distinct labelled questions and exactly one
        surviving operation. Otherwise nothing is retained and BEAN stays in
        explicit abstention/version-space mode. Refuted rules are never deleted.
        """
        domain = _text(domain, "domain", 100).casefold()
        if grammar not in OPS:
            raise ValueError("Unknown grammar")
        events = self.bank.journal.events()
        rules = [e["data"] for e in events if e["kind"] == "local_rule"
                 and e["data"]["domain"] == domain
                 and e["data"]["grammar"] == grammar]
        observations = self.labeled_observations(domain, grammar, events)
        if not rules or any(not _refuted(grammar, r["operation"], observations, self.k)
                            for r in rules):
            return {"schema": VERSION, "status": "no_revision_needed",
                    "lesson_retained": False, "model_invoked": False}
        refuted = [r["rule_id"] for r in rules]
        survivors = [op for op in OPS[grammar]
                     if _survives(grammar, op, observations, self.k)]
        distinct = {row["question"].casefold() for row in observations}
        base = {"schema": VERSION, "refuted_rule_ids": refuted,
                "surviving_hypotheses": survivors,
                "labelled_observations": len(observations),
                "model_invoked": False, "lesson_retained": False}
        if len(distinct) < 3:
            return {**base, "status": "abstain",
                    "reason": "insufficient_labelled_experience"}
        if len(survivors) != 1:
            return {**base, "status": "abstain",
                    "reason": ("ambiguous_hypothesis" if survivors
                               else "observations_contradict_all_candidates")}
        refs = list(dict.fromkeys(
            "feedback:" + row["inference_receipt_id"] for row in observations))
        rule = {
            "schema": VERSION, "domain": domain,
            "task_ref": "host-feedback-revision", "grammar": grammar,
            "operation": survivors[0], "evidence_refs": refs[-15:],
            "examples": [{
                "question_sha256": sha256(row["question"].encode()).hexdigest(),
                "answer_sha256": sha256(row["expected"].encode()).hexdigest()
            } for row in observations[-50:]],
            "development_examples": len(observations),
            "origin": "host_feedback_revision",
            "revises_rule_ids": refuted,
            "independent_validation": False,
            "external_model_used": False,
        }
        rule["rule_id"] = sha256(canonical(rule)).hexdigest()
        if any(e["kind"] == "local_rule" and e["data"].get("rule_id") == rule["rule_id"]
               for e in events):
            return {**base, "status": "already_retained",
                    "rule_id": rule["rule_id"], "lesson_retained": True}
        tip = self.bank.record_local_rule(rule)
        return {**base, "status": "revised_local_rule",
                "rule_id": rule["rule_id"], "operation": survivors[0],
                "journal_tip": tip, "lesson_retained": True,
                "independent_validation": False}

    def learn(self, *, domain, task_ref, examples, evidence_refs):
        domain = _text(domain, "domain", 100).casefold()
        task_ref = _text(task_ref, "task_ref", 200)
        if (not isinstance(examples, list) or not 3 <= len(examples) <= 20
                or not isinstance(evidence_refs, (tuple, list))
                or not 1 <= len(evidence_refs) <= 15):
            raise ValueError("Three or more examples and source references required")
        refs = [_text(r, "evidence reference", 500) for r in evidence_refs]
        parsed = []
        for row in examples:
            if not isinstance(row, dict) or set(row) != {"question", "answer"}:
                raise ValueError("Each example requires question and answer")
            q = _text(row["question"], "development question")
            a = _text(row["answer"], "development answer", 30)
            grammar, values = _parse(q)
            if not grammar:
                raise ValueError("No supported symbolic grammar")
            parsed.append((q, a, grammar, values))
        if (len({x[0].casefold() for x in parsed}) != len(parsed)
                or len({x[2] for x in parsed}) != 1):
            raise ValueError("Development questions must be distinct and share grammar")
        grammar = parsed[0][2]
        viable = [op for op in OPS[grammar]
                  if all(_solve(grammar, values, op) == expected
                         for _, expected, _, values in parsed)]
        # Prior host-labelled outcomes in this domain are evidence too: a
        # hypothesis already contradicted by experience cannot be relearned
        # merely by supplying fresh teaching examples.
        experience = self.labeled_observations(domain, grammar)
        if experience:
            dev_viable = viable
            viable = [op for op in viable
                      if not _refuted(grammar, op, experience, self.k)]
            if dev_viable and not viable:
                return {"schema": VERSION, "status": "abstain",
                        "reason": "candidate_refuted_by_prior_experience",
                        "surviving_hypotheses": [],
                        "refuted_by_experience": dev_viable,
                        "candidate_count": len(OPS[grammar]),
                        "model_invoked": False, "lesson_retained": False}
        # *Ambiguous* or internally contradictory teaching is not evidence
        # of a unique general rule. Never pick an arbitrary winner.
        if len(viable) != 1:
            return {"schema": VERSION, "status": "abstain",
                    "reason": ("ambiguous_hypothesis" if viable
                               else "observations_contradict_all_candidates"),
                    "surviving_hypotheses": viable,
                    "candidate_count": len(OPS[grammar]),
                    "model_invoked": False, "lesson_retained": False}
        rule = {
            "schema": VERSION, "domain": domain,
            "task_ref": task_ref, "grammar": grammar,
            "operation": viable[0], "evidence_refs": refs,
            "examples": [{
                "question_sha256": sha256(q.encode()).hexdigest(),
                "answer_sha256": sha256(a.encode()).hexdigest()
            } for q, a, _, _ in parsed],
            "development_examples": len(parsed),
            "independent_validation": False,
            "external_model_used": False,
        }
        if experience:
            # Only present when experience shaped the choice, so rule IDs of
            # journals without feedback are unchanged.
            rule["experience_refs"] = list(dict.fromkeys(
                "feedback:" + row["inference_receipt_id"]
                for row in experience))[-15:]
        rule["rule_id"] = sha256(canonical(rule)).hexdigest()
        existing = [r["data"] for r in self.bank.journal.events()
                    if r["kind"] == "local_rule"
                    and r["data"].get("rule_id") == rule["rule_id"]]
        if existing:
            return {"schema": VERSION, "status": "already_retained",
                    "rule_id": rule["rule_id"], "grammar": grammar,
                    "operation": viable[0], "lesson_retained": True,
                    "model_invoked": False}
        tip = self.bank.record_local_rule(rule)
        return {"schema": VERSION, "status": "learned_local_rule",
                "rule_id": rule["rule_id"], "grammar": grammar,
                "operation": viable[0], "development_examples": len(parsed),
                "journal_tip": tip, "lesson_retained": True,
                "independent_validation": False, "model_invoked": False}

    def reason(self, *, domain, task_ref, question):
        domain = _text(domain, "domain", 100).casefold()
        task_ref = _text(task_ref, "task_ref", 200)
        question = _text(question, "question")
        grammar, values = _parse(question)
        if not grammar:
            return self._abstain("unsupported_question_structure")
        events = self.bank.journal.events()
        rules = [e["data"] for e in events
                 if e["kind"] == "local_rule" and e["data"]["domain"] == domain
                 and e["data"]["grammar"] == grammar]
        if not rules:
            return self._abstain("no_learned_rule_in_domain")
        observations = self.labeled_observations(domain, grammar, events)
        active = [r for r in rules
                  if not _refuted(grammar, r["operation"], observations, self.k)]
        refuted_ids = [r["rule_id"] for r in rules if r not in active]
        if not active:
            return self._version_space(domain, task_ref, question, grammar,
                                       values, observations, refuted_ids)
        rules = active
        solutions = []
        for r in rules:
            predicted = _solve(grammar, values, r["operation"])
            if predicted is not None:
                solutions.append((predicted, r))
        if not solutions or len({a for a, _ in solutions}) != 1:
            return self._abstain("conflicting_or_inapplicable_rules")
        answer = solutions[0][0]
        record = {
            "schema": "bean.native.reasoning.inference.v1",
            "purpose": "local_rule_applied",
            "domain": domain, "task_ref": task_ref, "query": question,
            "answer": answer, "model_id": VERSION,
            "provider_kind": "native_local", "provider_response_id": None,
            "source_refs": list(dict.fromkeys(
                ref for _, rule in solutions for ref in rule["evidence_refs"])),
            "local_rule_ids": [rule["rule_id"] for _, rule in solutions],
            "selected_strategy": "native_symbolic",
            "verified_outcome": False,
            "event_sequence": len(events) + 1,
        }
        if refuted_ids:
            record["refuted_rule_ids"] = refuted_ids
        record["receipt_id"] = sha256(canonical(record)).hexdigest()
        tip = self.bank.record_inference(record)
        trace = ["parse:" + grammar, "test retained rule family"]
        if refuted_ids:
            trace.append("exclude %d rule(s) refuted by host feedback"
                         % len(refuted_ids))
        return {"schema": VERSION, "status": "locally_solved",
                "answer": answer, "receipt_id": record["receipt_id"],
                "journal_tip": tip, "model_invoked": False,
                "external_cost_usd": 0, "rules_used": record["local_rule_ids"],
                "refuted_rule_ids": refuted_ids,
                "trace": trace + ["apply:" + solutions[0][1]["operation"]],
                "independent_validation": False,
                "verified_outcome": False}

    def _version_space(self, domain, task_ref, question, grammar, values,
                       observations, refuted_ids):
        """Every retained rule is refuted: answer only what all survivors entail.

        The surviving hypotheses are the grammar's operations not contradicted
        by any labelled outcome. If they disagree on this question, abstain
        rather than guess. Nothing is retained here; see revise().
        """
        survivors = [op for op in OPS[grammar]
                     if _survives(grammar, op, observations, self.k)]
        predictions = {_solve(grammar, values, op) for op in survivors}
        if not survivors or None in predictions or len(predictions) != 1:
            result = self._abstain("retained_rules_refuted_by_host_feedback")
            result.update(refuted_rule_ids=refuted_ids,
                          surviving_hypotheses=survivors)
            return result
        answer = predictions.pop()
        record = {
            "schema": "bean.native.reasoning.inference.v1",
            "purpose": "local_rule_applied",
            "domain": domain, "task_ref": task_ref, "query": question,
            "answer": answer, "model_id": VERSION,
            "provider_kind": "native_local", "provider_response_id": None,
            "source_refs": list(dict.fromkeys(
                "feedback:" + row["inference_receipt_id"]
                for row in observations))[-15:],
            "local_rule_ids": [],
            "refuted_rule_ids": refuted_ids,
            "surviving_hypotheses": survivors,
            "selected_strategy": "native_experience_version_space",
            "verified_outcome": False,
            "event_sequence": len(self.bank.journal.events()) + 1,
        }
        record["receipt_id"] = sha256(canonical(record)).hexdigest()
        tip = self.bank.record_inference(record)
        return {"schema": VERSION, "status": "locally_solved",
                "answer": answer, "receipt_id": record["receipt_id"],
                "journal_tip": tip, "model_invoked": False,
                "external_cost_usd": 0, "rules_used": [],
                "refuted_rule_ids": refuted_ids,
                "surviving_hypotheses": survivors,
                "trace": ["parse:" + grammar,
                          "all retained rules refuted by host feedback",
                          "%d surviving hypotheses agree" % len(survivors)],
                "independent_validation": False,
                "verified_outcome": False}

    @staticmethod
    def _abstain(reason):
        return {"schema": VERSION, "status": "abstain", "reason": reason,
                "answer": None, "model_invoked": False,
                "external_cost_usd": 0, "verified_outcome": False}
