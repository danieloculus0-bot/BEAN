"""BEAN's universal experience cycle: one lifecycle for every capability, built from existing parts.

    recall -> predict -> select a tool -> act -> independent outcome -> evaluate
    -> retain (success or failure) -> challenge -> transfer test -> holdout audit
    -> scored checkpoint (survives restarts and model changes)

Nothing here is a new learning engine:
- the policy is BEAN's original SpongeTD Q-learner through ``LearningRuntime``;
- every episode and transfer decision is a receipt in the hash-chained
  ``ExperienceBank`` journal;
- transfer is decided by ``evaluate_transfer`` on probe tasks and certified only
  by ``audit_transfer`` on disjoint held-out tasks against frozen, memoryless,
  random and rule-of-thumb controls;
- a lesson that fails to transfer is recorded in the Contradiction Court, and
  the cycle stops applying it to that task family;
- restart recovery is SpongeTD's scored checkpoint: only memory evaluated
  against a baseline on 30+ episodes is restored.

The policy space is the *lesson*, not the domain: tasks from any domain that
map into the same abstract state share what was learned. That mapping is
written by a person for each task family. BEAN learns the policy over it,
not the mapping itself.
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

from bean.learning.experimental import ExperienceBank
from bean.learning.runtime import LearningRuntime
from bean.learning.transfer_gate import evaluate_transfer
from bean.learning.transfer_holdout import audit_transfer

CONTROLS = ("frozen", "no_memory", "grammar_matched", "strong")


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


@dataclass
class Rewards:
    correct: float = 10.0
    wrong: float = -20.0

    def score(self, correct: bool, cost: float) -> float:
        return (self.correct if correct else self.wrong) - cost


@dataclass
class ExperienceCycle:
    space: str                      # lesson space shared across domains, e.g. "estimate-trust"
    actions: tuple                  # e.g. ("coarse", "fine")
    policy_path: str
    bank_path: str
    registry: object                # ToolRegistry or NativeOrchestrator (same .tools / call surface)
    safe_action: str                # what to do when a lesson is refused for a task family
    rewards: Rewards = field(default_factory=Rewards)
    min_trials: int = 3             # every tool is tried this often per state before the policy is trusted
    strict_audit: bool = True       # best-constant controls + paired lower bound (False reproduces pre-fix audits)

    def __post_init__(self):
        self.runtime = LearningRuntime(self.policy_path, actions=self.actions)
        self.bank = ExperienceBank(self.bank_path)
        self._snapshots = {}
        self._episode = 0

    # --- recall and prediction -------------------------------------------
    def _key(self, state):
        return self.runtime.policy.key(self.runtime.scoped(self.space, state))

    def transfer_decision(self, family: str) -> dict | None:
        for row in reversed(self.bank.events_of("transfer")):
            if row["space"] == self.space and row["target_family"] == family:
                return row
        return None

    def recall(self, state, family: str) -> dict:
        q = self.runtime.policy.q.get(self._key(state))
        trials = {a: 0 for a in self.actions}
        for e in self.bank.events_of("episode"):
            if e["space"] == self.space and e["state"] == state and e["learned"]:
                trials[e["action"]] += 1
        return {"state": state, "q_values": dict(zip(self.actions, q)) if q else None,
                "episodes_in_state": sum(trials.values()), "trials": trials, "transfer": self.transfer_decision(family),
                "contradictions": self.open_contradictions()}

    def open_contradictions(self) -> list[dict]:
        from bean.cognition.contradiction_court import ContradictionCourt
        from bean.memory.store import get_store
        ContradictionCourt()  # ensures the court's tables exist
        return [dict(r) for r in get_store().fetchall(
            "SELECT conflict_id, claim_b_key, summary FROM claim_conflicts WHERE claim_a_key=? AND status='open'",
            (f"lesson:{self.space}",))]

    # --- one cycle -------------------------------------------------------------
    @staticmethod
    def _unavailable(task, registry) -> set:
        """Actions whose tool cannot be reached right now (a task may report them; default none)."""
        return set(task.unavailable(registry)) if hasattr(task, "unavailable") else set()

    def _policy_action(self, name: str, state, task_id: str, q_table=None, unavailable=frozenset()) -> str | None:
        """The action a named policy takes, or None (abstain) when it cannot act responsibly.

        With every tool available this is the original behavior. When the action a learned
        policy prefers is unavailable, it falls back to the best available action only if that
        action's learned value is not negative; otherwise it abstains rather than answer with a
        tool it has learned to distrust in this state. A never-visited state has all-zero values,
        so the fallback acts there: abstention needs learned evidence, not just ignorance.
        An abstention scores minus the observation cost (it earns nothing and loses nothing
        else); that keeps "don't know" cheaper than a wrong answer, a deliberate design choice.
        """
        available = [a for a in self.actions if a not in unavailable]
        if not available:
            return None
        if name in ("experienced", "frozen"):
            table = self.runtime.policy.q if q_table is None else q_table
            values = dict(zip(self.actions, table.get(self._key(state), [0.0] * len(self.actions))))
            best = max(self.actions, key=lambda a: values[a])
            if best in available:
                return best
            fallback = max(available, key=lambda a: values[a])
            return fallback if values[fallback] >= 0 else None
        if name == "no_memory":
            return available[0]  # what an untrained greedy policy does: the cheapest tool it can reach
        if name == "grammar_matched":
            return random.Random(f"grammar:{task_id}").choice(available)
        if name == "strong":
            return self.safe_action if self.safe_action in available else None
        if name.startswith("always:"):
            action = name.split(":", 1)[1]
            if action not in self.actions:
                raise ValueError(f"unknown action in {name}")
            return action if action in available else None
        raise ValueError(f"unknown policy {name}")

    def _abstain(self, task, state, observed, why) -> dict:
        return {"schema": "bean.experience_cycle.episode.v1", "space": self.space, "domain": task.domain,
                "family": task.family, "task_id": task.task_id, "state": state, "tool": "none (abstained)", "action": "abstain",
                "why": why, "predicted_reward": None, "reward": -observed["cost"], "discrepancy": None,
                "outcome": {"correct": None, "error": "abstained: required tool unavailable", "verified_by": None},
                "learned": False}

    def run(self, task, *, learn: bool, record: bool = True, policy: str = "experienced", honor_transfer: bool = True,
            snapshot: str | None = None) -> dict:
        observed = task.observe(self.registry)
        state = observed["state"]
        memory = self.recall(state, task.family)
        decision = memory["transfer"]["decision"] if memory["transfer"] else None
        refused = bool(honor_transfer and decision in ("rejected", "inconclusive"))
        unavailable = self._unavailable(task, self.registry)
        if refused:
            action, why = self.safe_action, f"lesson refused for {task.family}: {memory['transfer']['reason']}"
            if action in unavailable:
                receipt = self._abstain(task, state, observed, f"{why}; safe tool {action} unavailable")
                if record:
                    self.bank.record_episode(receipt)
                return receipt
        elif learn:
            self._episode += 1
            # The greedy controller never revisits an action once another pays off, so a tool it has
            # not tried often enough in this state is the only legal choice until it has been.
            # Unreachable tools are never legal.
            tried = memory["trials"]
            reachable = [a for a in self.actions if a not in unavailable]
            if not reachable:
                receipt = self._abstain(task, state, observed, "no tool reachable")
                if record:
                    self.bank.record_episode(receipt)
                return receipt
            least = min(reachable, key=lambda a: tried[a])
            legal = [least] if tried[least] < self.min_trials else reachable
            q_now = memory["q_values"] or {}
            if (unavailable and tried[least] >= self.min_trials and q_now
                    and max(q_now[a] for a in reachable) < 0 <= max(q_now[a] for a in unavailable)):
                # every reachable tool has been tried enough here and learned to fail, while the
                # unreachable one is the tool that works: do not practice a known failure
                self._episode -= 1
                receipt = self._abstain(task, state, observed, "learned tool unreachable; reachable tools "
                                                               "have learned negative value in this state")
                if record:
                    self.bank.record_episode(receipt)
                return receipt
            choice = self.runtime.choose(episode_id=f"{self.space}:{self._episode}", domain=self.space, state=state,
                                         location_ref=state, legal_actions=legal)
            action = choice["action"]
            why = f"exploring {least} ({tried[least]}/{self.min_trials} trials)" if len(legal) == 1 else "policy (learning)"
        else:
            table = self._snapshots[snapshot] if snapshot else None
            action, why = self._policy_action(policy, state, task.task_id, table, unavailable), f"policy {policy} (frozen)"
            if action is None:
                receipt = self._abstain(task, state, observed, f"policy {policy}: preferred tool unavailable and "
                                                               "the reachable alternatives are expected to fail")
                if record:
                    self.bank.record_episode(receipt)
                return receipt
        q = memory["q_values"] or {}
        predicted = q.get(action)
        result = task.act(self.registry, action)
        verdict = task.verify(result["answer"])
        cost = observed["cost"] + result["cost"]
        reward = self.rewards.score(verdict["correct"], cost)
        if learn and not refused:
            self.runtime.feedback(episode_id=f"{self.space}:{self._episode}", reward=reward, done=True)
        receipt = {"schema": "bean.experience_cycle.episode.v1", "space": self.space, "domain": task.domain,
                   "family": task.family, "task_id": task.task_id, "state": state, "tool": result["tool"],
                   "action": action, "why": why, "predicted_reward": predicted, "reward": reward,
                   "discrepancy": None if predicted is None else round(reward - predicted, 6),
                   "outcome": {"correct": verdict["correct"], "error": verdict["error"],
                               "verified_by": verdict["verified_by"]},
                   "learned": bool(learn and not refused)}
        if record:
            self.bank.record_episode(receipt)
        return receipt

    # --- transfer and holdout ------------------------------------------------
    def snapshot(self, name: str):
        self._snapshots[name] = {k: list(v) for k, v in self.runtime.policy.q.items()}

    def _reward_fn(self, tasks: dict, frozen: str | None):
        """Realized reward of a named policy on one task; never learns or records."""
        def reward(policy, task_id):
            task = tasks[task_id]
            observed = task.observe(self.registry)
            table = self._snapshots.get(frozen, {}) if policy == "frozen" else None
            action = self._policy_action(policy, observed["state"], task_id, table, self._unavailable(task, self.registry))
            if action is None:
                return -observed["cost"]
            result = task.act(self.registry, action)
            verdict = task.verify(result["answer"])
            return self.rewards.score(verdict["correct"], observed["cost"] + result["cost"])
        return reward

    def transfer(self, family: str, *, probes: list, holdouts: list, frozen_snapshot: str | None = None) -> dict:
        """Apply the lesson to a new task family only if it beats every control on unseen tasks.

        Once a family's decision is rejected or inconclusive, ``run`` uses the safe
        action for that family instead of the lesson.
        """
        tasks = {t.task_id: t for t in probes + holdouts}
        reward = self._reward_fn(tasks, frozen_snapshot)
        # The question for a new family is "is the lesson better than the safe default here?"
        selection = evaluate_transfer(retained="experienced", alternative="strong",
                                      probe_ids=[t.task_id for t in probes], reward=reward)
        audit = None
        if selection["selected"] == "experienced":
            constants = {f"always:{a}": f"always:{a}" for a in self.actions} if self.strict_audit else None
            audit = audit_transfer(selection=selection, holdout_ids=[t.task_id for t in holdouts], reward=reward,
                                   controls={c: c for c in CONTROLS}, constants=constants,
                                   require_bound=self.strict_audit)
            decision = "accepted" if audit["passed"] else "rejected"
            if audit["passed"]:
                reason = ("beat every control and every constant action on held-out tasks with a paired 95% "
                          "lower bound above zero" if self.strict_audit else "beat every control on held-out tasks")
            elif audit.get("bound_note"):
                decision, reason = "inconclusive", audit["bound_note"]
            elif self.strict_audit and self._constant_equivalent(audit):
                # Not a learned distinction (it ties a family-wide constant action), but it beats
                # every named control - the safe default included - with a paired bound, and no
                # constant is demonstrably better. Refusing it would force the safe default, which
                # is measurably worse (multi-tool lab: -23 vs +9.5). Use it; label it honestly.
                tied = [k for k in audit["constants"] if audit["lower_95_bounds"][k] <= 0]
                decision = "accepted_constant"
                reason = (f"no better than {', '.join(tied)} on held-out tasks (a family-wide default, not a "
                          "learned distinction); beats every named control incl. the safe default")
            else:
                worse = [k for k, v in audit["advantages"].items() if v <= 0]
                weak = [k for k, v in audit.get("lower_95_bounds", {}).items() if v <= 0 and k not in worse]
                reason = (f"did not beat {', '.join(worse)} on held-out tasks" if worse else
                          f"advantage over {', '.join(weak)} not distinguishable from zero (paired 95% bound)")
        elif selection["selected"] == "strong":
            decision, reason = "rejected", "worse than the safe default on probe tasks"
        else:
            decision, reason = "inconclusive", "probe tasks could not separate the lesson from no memory"
        conflict = self._contradiction(family, reason) if decision == "rejected" else None
        receipt = {"schema": "bean.experience_cycle.transfer.v1", "space": self.space, "target_family": family,
                   "decision": decision, "reason": reason, "selection_sha256": selection["evidence_sha256"],
                   "audit_sha256": audit["evidence_sha256"] if audit else None,
                   "holdout_means": audit["means"] if audit else None,
                   "holdout_lower_95_bounds": audit.get("lower_95_bounds") if audit else None,
                   "strict_audit": self.strict_audit,
                   "probe_advantage": selection["average_advantage"], "conflict_id": conflict}
        self.bank.record_transfer(receipt)
        return {**receipt, "selection": selection, "audit": audit}

    @staticmethod
    def _constant_equivalent(audit) -> bool:
        lower, upper = audit["lower_95_bounds"], audit["upper_95_bounds"]
        named = [k for k in CONTROLS]
        return (all(lower[k] > audit["minimum_advantage"] for k in named)
                and all(upper[k] >= 0 for k in audit["constants"]))

    def _contradiction(self, family: str, reason: str) -> str:
        from bean.cognition.contradiction_court import ClaimConflict, ConflictType, ContradictionCourt
        court = ContradictionCourt()
        conflict = ClaimConflict(claim_a_key=f"lesson:{self.space}", claim_b_key=f"transfer:{family}",
                                 conflict_type=ConflictType.OUTCOME_CONFLICT, severity=0.6,
                                 summary=f"Lesson '{self.space}' failed to transfer to {family}: {reason}")
        court.persist_conflict(conflict)
        court.persist_verdict(court.judge(conflict))
        return conflict.conflict_id

    # --- persistence -----------------------------------------------------------
    def checkpoint(self, validation: list) -> dict:
        """Score the current policy against no memory on 30+ validation tasks; only then persist it."""
        if len(validation) < 30:
            raise ValueError("at least 30 validation tasks required to file a learned policy")
        reward = self._reward_fn({t.task_id: t for t in validation}, None)
        rows = [{"task_id": t.task_id, "experienced": reward("experienced", t.task_id),
                 "no_memory": reward("no_memory", t.task_id)} for t in validation]
        baseline = sum(r["no_memory"] for r in rows) / len(rows)
        candidate = sum(r["experienced"] for r in rows) / len(rows)
        return self.runtime.checkpoint(baseline=baseline, candidate=candidate, samples=len(rows),
                                       evaluation_sha256=_sha(rows))

    def close(self):
        self.runtime.close()
        self.bank.close()
