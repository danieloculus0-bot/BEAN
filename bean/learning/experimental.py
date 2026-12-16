"""Experimental adaptive learning: source-grounded nodes and matched trials.

Reuses BEAN's actual hash-chained Autodev Journal. No model weight updates,
external action privileges, or origin-identity mutations. A positive score
from synthetic experiments is NOT evidence of autonomous model learning.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
import json
import re
from unicodedata import normalize

from bean.optimization.autodev import Journal, canonical

SCHEMA = "bean.adaptive_lab026.v1"
ARMS = ("cold", "reflection", "skill", "prompt", "placebo")
NODES = {
    "memory": ("Letta-style persistent history", "bean.memory.store", "existing"),
    "reflection": ("Reflexion-style outcome reflection", "bean.reflection.reflect", "adapter"),
    "skill": ("Voyager-style reusable task skill", "bean.optimization.autodev", "adapter"),
    "prompt": ("GEPA-style candidate prompt search", "bean.optimization.selection", "adapter"),
    "bridge": ("BEAN AI Bridge evidence replay", "bean.integration.evidence_bridge", "adapter"),
    "weights": ("Agent Lightning weight learning", None, "not_implemented"),
    "self_revision": ("Darwin Goedel code trial", "bean.optimization.autodev", "existing_lab"),
}


def assess_nodes(bridge_present=False):
    """Dependency presence, not a synthetic claim of node effectiveness."""
    origin = json.loads((Path(__file__).resolve().parents[2] /
                         "memory/identity/origin_record.json").read_text())
    values = set(origin["core_values"])
    if not {"truth", "evidence", "continuity", "learning from outcomes", "independence"} <= values:
        raise ValueError("BEAN origin compatibility must be checked explicitly")
    report = []
    for name, (inspiration, package, state) in NODES.items():
        present = bool(find_spec(package)) if package else False
        if name == "bridge":
            present = bool(bridge_present)
        report.append({
            "node": name, "inspiration": inspiration, "source_state": state,
            "dependency_present": present,
            "viability": "research_only" if package is None else
                         "source_present_not_benchmarked" if present else "dependency_missing",
            "learning_improvement_verified": False,
            "origin_values_unchanged": True,
        })
    return report


@dataclass(frozen=True)
class Lesson:
    lesson_id: str
    strategy: str
    domain: str
    text: str
    evidence_refs: tuple[str, ...]
    observed_outcome: str

    def __post_init__(self):
        if self.strategy not in {"reflection", "skill", "prompt"}:
            raise ValueError("Unsupported lesson strategy")
        if not all((self.lesson_id, self.domain, self.text, self.observed_outcome)):
            raise ValueError("Incomplete retained lesson")
        if not self.evidence_refs or any(not x for x in self.evidence_refs):
            raise ValueError("Lesson requires original evidence receipts")


@dataclass(frozen=True)
class TrialCase:
    task_id: str
    domain: str
    public_question: str
    expected: str


class ExperienceBank:
    """A typed view over BEAN's already-installed append-only SHA journal."""
    def __init__(self, path):
        self.journal = Journal(path)
        self.lessons()

    def _append(self, kind, data):
        # Journal.append() verifies the entire SHA chain before writing.
        # Asking journal.events() for the length first redundantly verifies
        # every historical event a second time on *every* new observation.
        count = self.journal.db.execute(
            "SELECT COUNT(*) FROM attempts").fetchone()[0]
        event = {"schema": SCHEMA, "kind": kind, "data": data,
                 "objective": "lab026", "iteration": int(count) + 1}
        return self.journal.append(event)

    def lessons(self, strategy=None, domain=None):
        found = []
        for record in self.journal.events():
            if record.get("schema") != SCHEMA or record.get("kind") not in ("lesson", "trial", "selection", "inference", "feedback", "judgment", "judgment_feedback", "research", "local_rule", "composed_rule", "composition_comparison",
                                                                                  "episode", "transfer", "exchange"):
                raise ValueError("Invalid adaptive journal event type")
            if record["kind"] == "lesson":
                raw = dict(record["data"])
                raw["evidence_refs"] = tuple(raw["evidence_refs"])
                lesson = Lesson(**raw)
                if ((strategy is None or lesson.strategy == strategy)
                        and (domain is None or lesson.domain == domain)):
                    found.append(lesson)
        return found

    def add(self, lesson):
        if not isinstance(lesson, Lesson):
            raise TypeError("Expected typed lesson")
        if lesson.lesson_id in {x.lesson_id for x in self.lessons()}:
            raise ValueError("Duplicate lesson identity")
        return self._append("lesson", asdict(lesson))

    def record_judgment(self, receipt):
        """Persist host-attested advice selection without authenticating truth."""
        if (not isinstance(receipt, dict)
                or receipt.get("schema") != "bean.judgment.v1"
                or receipt.get("decision") not in ("adopt", "defer", "explore")
                or receipt.get("source_metadata_origin") !=
                   "host_attested_not_independently_authenticated"
                or receipt.get("external_truth_verified") is not False
                or not isinstance(receipt.get("receipt_id"), str)
                or len(receipt["receipt_id"]) != 64):
            raise ValueError("Invalid judgment receipt")
        return self._append("judgment", receipt)

    def record_judgment_feedback(self, event):
        """Retain source-linked host outcomes, including negative feedback."""
        if (not isinstance(event, dict)
                or event.get("schema") != "bean.judgment.feedback.v1"
                or event.get("outcome") not in
                   ("supported", "refuted", "inconclusive")
                or event.get("outcome_origin") != "host_reported"
                or not event.get("evidence_refs")):
            raise ValueError("Invalid judgment outcome")
        return self._append("judgment_feedback", event)

    def record_trial(self, receipt):
        if receipt.get("schema") != SCHEMA:
            raise ValueError("Incorrect experiment schema")
        return self._append("trial", receipt)

    def record_local_rule(self, receipt):
        """Retain a uniquely induced CPU-only procedural hypothesis in BEAN."""
        if (not isinstance(receipt, dict)
                or receipt.get("schema") != "bean.native.symbolic.v1"
                or receipt.get("grammar") not in ("tags", "gauge")
                or not isinstance(receipt.get("domain"), str)
                or not isinstance(receipt.get("rule_id"), str)
                or len(receipt["rule_id"]) != 64
                or not isinstance(receipt.get("examples"), list)
                or len(receipt["examples"]) < 3
                or receipt.get("external_model_used") is not False
                or len(canonical(receipt)) > 18000):
            raise ValueError("Invalid native local reasoning evidence")
        return self._append("local_rule", receipt)

    def record_composed_rule(self, receipt):
        """Retain a typed composition referencing two *existing* local rules."""
        if (not isinstance(receipt, dict)
                or receipt.get("schema") != "bean.native.composition.v1"
                or not isinstance(receipt.get("domain"), str)
                or not receipt["domain"].strip()
                or not isinstance(receipt.get("parent_rule_ids"), list)
                or len(receipt["parent_rule_ids"]) != 2
                or len(set(receipt["parent_rule_ids"])) != 2
                or not isinstance(receipt.get("development_question_sha256"), list)
                or not 4 <= len(receipt["development_question_sha256"]) <= 12
                or len(set(receipt["development_question_sha256"]))
                   != len(receipt["development_question_sha256"])
                or not receipt.get("uniquely_supported_by_development") is True
                or receipt.get("independent_validation") is not False
                or receipt.get("model_invoked") is not False
                or receipt.get("actions_authorized") is not False
                or not isinstance(receipt.get("evidence_refs"), list)
                or not receipt["evidence_refs"]
                or not isinstance(receipt.get("rule_id"), str)
                or len(receipt["rule_id"]) != 64
                or len(canonical(receipt)) > 20000):
            raise ValueError("Invalid composed reasoning evidence")
        from .composition import JOINS
        if receipt.get("join") not in JOINS:
            raise ValueError("Unknown symbolic composition join")
        rules = {row["data"]["rule_id"]: row["data"]
                 for row in self.journal.events() if row["kind"] == "local_rule"}
        if any(r not in rules for r in receipt["parent_rule_ids"]):
            raise ValueError("Cannot compose nonexistent or unretained rule")
        if (rules[receipt["parent_rule_ids"][0]]["domain"]
                == rules[receipt["parent_rule_ids"][1]]["domain"]):
            raise ValueError("Composition requires different source domains")
        check = dict(receipt)
        rule_id = check.pop("rule_id")
        if sha256(canonical(check)).hexdigest() != rule_id:
            raise ValueError("Composed rule identity does not match content")
        return self._append("composed_rule", receipt)

    def record_composition_comparison(self, receipt):
        """Append reason-coded, matched developmental program outcomes."""
        if (not isinstance(receipt, dict)
                or receipt.get("schema") != "bean.native.composition.comparison.v1"
                or not isinstance(receipt.get("domain"), str)
                or not receipt["domain"]
                or not isinstance(receipt.get("task_ref"), str)
                or not receipt["task_ref"]
                or not isinstance(receipt.get("development_question_sha256"), list)
                or not 4 <= len(receipt["development_question_sha256"]) <= 12
                or len(set(receipt["development_question_sha256"]))
                   != len(receipt["development_question_sha256"])
                or not all(isinstance(h, str) and len(h) == 64
                           for h in receipt["development_question_sha256"])
                or receipt.get("development_cases") != len(
                    receipt["development_question_sha256"])
                or not isinstance(receipt.get("evidence_refs"), list)
                or not receipt["evidence_refs"]
                or not isinstance(receipt.get("results"), list)
                or not 1 <= len(receipt["results"]) <= 792
                or receipt.get("matched_control") !=
                   "all_candidate_programs_same_development_examples"
                or receipt.get("evaluation_origin") != "host_supplied_development_answers"
                or receipt.get("independent_validation") is not False
                or receipt.get("model_invoked") is not False
                or receipt.get("actions_authorized") is not False
                or len(canonical(receipt)) > 250000):
            raise ValueError("Invalid composition comparison")
        from .composition import JOINS
        candidates = set()
        parents = {e["data"]["rule_id"] for e in self.journal.events()
                   if e["kind"] == "local_rule"}
        for result in receipt["results"]:
            if (not isinstance(result, dict)
                    or not isinstance(result.get("parent_rule_ids"), list)
                    or len(result["parent_rule_ids"]) != 2
                    or any(r not in parents for r in result["parent_rule_ids"])
                    or result.get("join") not in JOINS
                    or any(type(result.get(k)) is not int or result[k] < 0
                           for k in ("correct", "wrong", "unavailable"))
                    or sum(result[k] for k in ("correct", "wrong", "unavailable"))
                       != receipt["development_cases"]
                    or not isinstance(result.get("reason_counts"), dict)
                    or sum(result["reason_counts"].values())
                       != receipt["development_cases"]
                    or any(v < 0 or type(v) is not int
                           for v in result["reason_counts"].values())):
                raise ValueError("Invalid matched program score")
            key = (tuple(result["parent_rule_ids"]), result["join"])
            if key in candidates:
                raise ValueError("Duplicate program in comparison")
            candidates.add(key)
        check = dict(receipt)
        comparison_id = check.pop("comparison_id", None)
        if not isinstance(comparison_id, str) or len(comparison_id) != 64 or (
                sha256(canonical(check)).hexdigest() != comparison_id):
            raise ValueError("Composition comparison hash mismatch")
        seen = {
            h for event in self.journal.events()
            if event["kind"] == "composition_comparison"
            and event["data"]["domain"] == receipt["domain"]
            for h in event["data"]["development_question_sha256"]
        }
        if seen.intersection(receipt["development_question_sha256"]):
            raise ValueError("A comparison cannot credit repeated development questions")
        return self._append("composition_comparison", receipt)

    def record_research(self, receipt):
        """Keep bounded unverified web evidence in BEAN's original SHA journal."""
        if (not isinstance(receipt, dict) or receipt.get("schema") !=
                "bean.native.web_research.v1"
                or not isinstance(receipt.get("domain"), str)
                or not isinstance(receipt.get("question"), str)
                or not isinstance(receipt.get("sources"), list)
                or len(receipt["sources"]) > 3
                or any(not isinstance(source, dict)
                       or not isinstance(source.get("url"), str)
                       or not isinstance(source.get("text_sha256"), str)
                       or len(source["text_sha256"]) != 64
                       for source in receipt["sources"])
                or len(canonical(receipt)) > 20000
                or receipt.get("web_facts_independently_verified") is not False):
            raise ValueError("Invalid unverified web research receipt")
        return self._append("research", receipt)

    def record_inference(self, receipt):
        """Append model input/answer with actual provider identity, not reward."""
        if (not isinstance(receipt, dict) or receipt.get("schema") !=
                "bean.native.reasoning.inference.v1"
                or not isinstance(receipt.get("model_id"), str)
                or not receipt["model_id"]
                or not isinstance(receipt.get("answer"), str)
                or (not receipt["answer"] and receipt.get("status") != "failed")
                or (receipt.get("status") == "failed"
                    and (not isinstance(receipt.get("exception_class"), str)
                         or not receipt["exception_class"]))):
            raise ValueError("Invalid model inference evidence")
        return self._append("inference", receipt)

    def record_feedback(self, event):
        """Durably retain both successful and failed host-observed outcomes."""
        if (not isinstance(event, dict)
                or event.get("schema") != "bean.native.reasoning.feedback.v1"
                or event.get("outcome_origin") != "host_reported"
                or not isinstance(event.get("source_refs"), list)
                or not event["source_refs"]
                or not isinstance(event.get("receipt_id"), str)
                or len(event["receipt_id"]) != 64
                or type(event.get("matched")) is not bool):
            raise ValueError("Invalid host feedback evidence")
        known = [row["data"] for row in self.journal.events()
                 if row.get("kind") == "inference"
                 and row["data"].get("receipt_id") == event["receipt_id"]
                 and row["data"].get("purpose") in ("selected_strategy_applied", "research_answer", "local_rule_applied", "local_cold_inference", "local_composition_applied")]
        if len(known) != 1:
            raise ValueError("Feedback source inference not found")
        return self._append("feedback", event)

    def record_selection(self, selection):
        """Persist the measured choice, linked to an earlier evaluation receipt."""
        if (selection.get("schema") != "bean.lab026.strategy_choice.v1"
                or selection.get("arm") not in ("cold", "reflection", "skill", "prompt")
                or not isinstance(selection.get("domain"), str)
                or not selection["domain"].strip()):
            raise ValueError("Invalid strategy selection")
        receipts = {
            row["data"].get("receipt_hash") for row in self.journal.events()
            if row.get("kind") == "trial"
        }
        if selection.get("source_trial_hash") not in receipts:
            raise ValueError("Strategy cannot be selected without a recorded trial")
        return self._append("selection", selection)

    # --- universal experience cycle (bean.learning.experience_cycle) ------------
    def record_episode(self, receipt):
        """One recall -> predict -> act -> outcome -> evaluate cycle, with its independent verdict."""
        if (not isinstance(receipt, dict) or receipt.get("schema") != "bean.experience_cycle.episode.v1"
                or not isinstance(receipt.get("domain"), str) or not isinstance(receipt.get("tool"), str)
                or not isinstance(receipt.get("outcome"), dict) or "verified_by" not in receipt["outcome"]
                or len(canonical(receipt)) > 12000):
            raise ValueError("Invalid experience episode receipt")
        return self._append("episode", receipt)

    def record_transfer(self, receipt):
        """A measured decision to apply (or refuse) a lesson in another domain."""
        if (not isinstance(receipt, dict) or receipt.get("schema") != "bean.experience_cycle.transfer.v1"
                or receipt.get("decision") not in ("accepted", "accepted_constant", "rejected", "inconclusive")
                or not isinstance(receipt.get("target_family"), str)
                or not isinstance(receipt.get("selection_sha256"), str)
                or len(canonical(receipt)) > 18000):
            raise ValueError("Invalid transfer receipt")
        return self._append("transfer", receipt)

    def record_exchange(self, receipt):
        """Knowledge crossing the AXIOM boundary in either direction, with provenance."""
        if (not isinstance(receipt, dict) or receipt.get("schema") != "bean.experience_cycle.exchange.v1"
                or receipt.get("direction") not in ("axiom_to_bean", "bean_to_axiom")
                or not receipt.get("source_ref") or receipt.get("status") not in ("available", "retracted", "proposed")):
            raise ValueError("Invalid knowledge exchange receipt")
        return self._append("exchange", receipt)

    def events_of(self, kind):
        return [row["data"] for row in self.journal.events()
                if row.get("schema") == SCHEMA and row.get("kind") == kind]

    def selected_arm(self, domain):
        for row in reversed(self.journal.events()):
            if row.get("kind") == "selection" and row["data"]["domain"] == domain:
                return row["data"]["arm"]
        raise ValueError("No measured strategy selection for domain " + str(domain))

    def close(self):
        self.journal.close()


_TOKENS = re.compile(r"[a-z0-9]+")
# A bounded lexical relevance gate, not semantic retrieval. These high-frequency
# task/question words should never qualify a retained lesson by themselves.
# Keep informative one-character tags/numbers available for technical tasks.
_RECALL_STOPWORDS = frozenset((
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by",
    "can", "could", "did", "do", "does", "for", "from", "had", "has",
    "have", "how", "i", "in", "into", "is", "it", "its", "me", "my",
    "of", "on", "or", "our", "should", "that", "the", "their", "there",
    "these", "this", "those", "to", "was", "were", "what", "when",
    "where", "which", "who", "why", "will", "with", "would", "you",
    "your", "task", "procedure", "step", "steps", "expected", "observed",
    "unverified", "hypothesis", "candidate", "reported",
))


# Version identifiers such as "v1.6" previously split into "v1" and "6": the
# dotless spelling "v16" then shared no term with it, while unrelated versions
# ("v1.5", "v1.6") falsely shared "v1". Collapse a v-prefixed dotted version
# into one dotless token so both spellings match and distinct versions do not.
# Bounded lexical rule: "v1.16" and "v11.6" both become "v116", and bare
# numbers or "version 1.6" are left unchanged.
_VERSION = re.compile(r"(?<![a-z0-9])v(\d+(?:\.\d+)+)(?![a-z0-9]|\.\d)")


def _collapse_versions(text):
    return _VERSION.sub(lambda m: "v" + m.group(1).replace(".", ""), text)


def informative_recall_terms(text):
    """Deterministic lexical terms; no semantic or source-authentication claim."""
    return set(_TOKENS.findall(_collapse_versions(text.casefold()))) - _RECALL_STOPWORDS


def task_lesson_matches(bank, *, strategy, domain, query, limit=3):
    """Rank prior lessons using only task text, without target answers.

    The same deterministic retrieval is used by the BEAN decision packet and
    the task-aware matched evaluator. Neither path gets expected labels.
    """
    terms = informative_recall_terms(query)
    if not terms:
        return []
    matches = []
    for index, item in enumerate(bank.lessons(strategy=strategy, domain=domain)):
        # A lesson learned from a specific Bridge evidence definition is
        # scoped to that concept, not all tasks containing generic words like
        # "sensor" or "inspection". Unscoped procedural lessons keep their
        # existing domain/lexical behavior and can generalize normally.
        scopes = [ref[len("bridge_concept:"):] for ref in item.evidence_refs
                  if ref.startswith("bridge_concept:")]
        if scopes and not any(
            re.search(r"(?<![a-z0-9_])" + re.escape(scope) +
                      r"(?![a-z0-9_])", query.casefold())
            for scope in scopes
        ):
            continue
        overlap = len(terms & informative_recall_terms(item.text))
        if overlap:
            matches.append((overlap, index, item))
    matches.sort(key=lambda row: (-row[0], -row[1], row[2].lesson_id))
    return [(score, item) for score, _, item in matches[:limit]]


def question_fingerprint(question):
    """Question identity for contamination checks, excluding hidden answers.

    Normalize Unicode compatibility forms, case and spacing so a changed task
    ID or superficial text variation cannot turn a previously seen question
    into a purported unseen evaluation.
    """
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question must be nonempty text")
    normalized = " ".join(normalize("NFKC", question).casefold().split())
    return sha256(normalized.encode("utf-8")).hexdigest()


def material_for(bank, arm, domain, *, query=None):
    """Context-only adaptation; unrelated-domain lessons form placebo.

    A task-aware trial uses exactly the retrieval BEAN's decision interface
    uses. Legacy Lab026 experiments without query keep their existing scope.
    """
    if arm == "adaptive":
        return material_for(bank, bank.selected_arm(domain), domain, query=query)
    if arm == "cold":
        return ""
    strategy = "reflection" if arm == "placebo" else {
        "reflection": "reflection", "skill": "skill", "prompt": "prompt"}[arm]
    relevant = bank.lessons(strategy=strategy)
    if arm == "placebo":
        relevant = [x for x in relevant if x.domain != domain]
    else:
        relevant = [x for x in relevant if x.domain == domain]
        if query is not None:
            relevant = [item for _, item in task_lesson_matches(
                bank, strategy=strategy, domain=domain, query=query, limit=3)]
    return "\n".join(x.text for x in relevant[:3])


def run_paired_trial(*, bank, cases, model, judge, arms=ARMS,
                     context_chars=800, replicates=1, task_aware=False):
    """Matched questions, single provider ID, held-out labels owned by judge.

    A model only receives public_question and context. The judge receives
    expected and model output. Independent provenance is NOT assumed.
    """
    if (not cases or type(task_aware) is not bool
            or not 40 <= context_chars <= 12000 or
            not 1 <= replicates <= 20 or len(set(arms)) != len(arms) or
            any(arm not in (*ARMS, "adaptive") for arm in arms)):
        raise ValueError("Invalid trial")
    if model.provider_kind not in ("synthetic_fixture", "real_model") or not model.model_id:
        raise ValueError("Model fingerprint and true provider type required")
    if len({c.task_id for c in cases}) != len(cases):
        raise ValueError("Task identifiers must be distinct")
    # Public question hashes are part of the audit receipt, never expected
    # answers. Duplicate tasks with renamed IDs are not fresh evidence.
    question_hashes = [question_fingerprint(case.public_question) for case in cases]
    if task_aware and len(set(question_hashes)) != len(question_hashes):
        raise ValueError("Task-aware trial contains duplicate public questions")
    records = []
    for repetition in range(replicates):
        for i, case in enumerate(cases):
            order = list(arms)
            shift = (i + repetition) % len(order)
            order = order[shift:] + order[:shift]
            for arm in order:
                context = material_for(
                    bank, arm, case.domain,
                    query=case.public_question if task_aware else None)
                context = (context[:context_chars].ljust(context_chars)
                           if arm != "cold" else "")
                answer = model.complete(case.public_question, context)
                if not isinstance(answer, str):
                    raise TypeError("Model reply must be text")
                passed = judge(case.expected, answer)
                if type(passed) is not bool:
                    raise TypeError("Evaluator must return actual Boolean verdict")
                records.append({
                    "task_id": case.task_id, "arm": arm, "replicate": repetition,
                    "question_sha256": question_hashes[i],
                    "context_sha256": sha256(context.encode()).hexdigest(),
                    "answer_sha256": sha256(answer.encode()).hexdigest(),
                    "passed": passed,
                })
    counts = {a: sum(x["passed"] for x in records if x["arm"] == a) for a in arms}
    receipt = {
        "schema": SCHEMA, "provider_kind": model.provider_kind,
        "model_id": model.model_id, "arms": list(arms),
        "cases": len(cases), "replicates": replicates,
        "context_chars": context_chars, "scores": counts,
        "question_fingerprint": "NFKC_casefold_whitespace_sha256_v1",
        "context_policy": ("same_task_lexical_retrieval_as_decide_v1"
                           if task_aware else "legacy_domain_first_three"),
        "records": records, "model_weights_modified": False,
        "independent_evaluation_authenticated": False,
        "promotion": "none",
        "verdict": ("synthetic_fixture_not_learning_proof"
                    if model.provider_kind == "synthetic_fixture"
                    else "needs_external_blind_replication"),
    }
    receipt["receipt_hash"] = sha256(canonical(receipt)).hexdigest()
    receipt["journal_tip"] = bank.record_trial(receipt)
    return receipt
