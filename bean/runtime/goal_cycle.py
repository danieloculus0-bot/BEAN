"""BEAN native goal autonomy: choose, act, observe, persist and reconsider.

Design adapted from the MIT-licensed AutoGPT Classic agent-loop pattern.
Original implementation, no upstream code copied. Core owns the memory.
"""
from __future__ import annotations

import json
import hashlib
import math
import uuid
from datetime import datetime, timezone
from typing import Callable, Mapping, Optional

from ..cognition.goal_state import ensure_goal_table, goal_plan, plan_proposal_id
from ..memory.store import get_store
from .task_engine import TaskEngine

SCHEMA = """
CREATE TABLE IF NOT EXISTS bean_goal_runs (
 run_id TEXT PRIMARY KEY,
 proposal_id TEXT NOT NULL UNIQUE,
 action_type TEXT NOT NULL,
 started_at TEXT NOT NULL,
 finished_at TEXT,
 state TEXT NOT NULL CHECK(state IN ('running','success','n/a','failed','unknown')),
 decision_json TEXT NOT NULL,
 result_json TEXT,
 error TEXT,
 FOREIGN KEY(proposal_id) REFERENCES cognition_goal_proposals(proposal_id)
);
CREATE INDEX IF NOT EXISTS idx_goal_runs_action ON bean_goal_runs(action_type,state);
CREATE TABLE IF NOT EXISTS bean_goal_feedback (
 run_id TEXT PRIMARY KEY REFERENCES bean_goal_runs(run_id),
 evaluated_at TEXT NOT NULL, result_sha256 TEXT,
 verdict_json TEXT NOT NULL, verdict_sha256 TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class GoalCycle:
    """Execute persisted self-generated internal goals using registered actions.

    No shell, network, hardware or general code execution is introduced.
    The host registers real actions; the model may only propose goals.
    """

    def __init__(self, actions: Mapping[str, Callable[[dict], object]], *,
                 event_sink: Optional[Callable[[dict], None]] = None):
        if not actions or not all(isinstance(k, str) and k and callable(v)
                                  for k, v in actions.items()):
            raise ValueError("GoalCycle needs registered named handlers")
        self.actions = dict(actions)
        self.admission_filters = {}
        self.admission_observations = {}
        self.store = get_store()
        ensure_goal_table()
        self.store._conn().executescript(SCHEMA)
        self.store.commit()
        self.event_sink = event_sink or (lambda event: None)

    def register_admission(self, tool, callback):
        if not isinstance(tool,str) or not tool or tool in self.admission_filters or not callable(callback):
            raise ValueError('Invalid or duplicate admission filter')
        self.admission_filters[tool] = callback

    def _admit(self, detail, decisions):
        tool = detail.get('tool') if isinstance(detail,dict) else None
        if not isinstance(tool,str) or tool not in self.admission_filters:
            return True
        if tool not in decisions:
            try:
                verdict = self.admission_filters[tool]()
                if not isinstance(verdict,dict) or type(verdict.get('allowed')) is not bool:
                    raise ValueError('Invalid admission result')
            except Exception:
                verdict = {'allowed':False,'reason':'admission_error'}
            decisions[tool] = verdict
            self.admission_observations[tool] = verdict
        return decisions[tool]['allowed']

    def recover_interrupted(self) -> int:
        """Unknown external outcomes must never be automatically replayed."""
        conn = self.store._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute(
                "SELECT run_id,proposal_id FROM bean_goal_runs WHERE state='running'"
            ).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE bean_goal_runs SET state='unknown',finished_at=?,"
                    "error='interrupted; effect unknown' WHERE run_id=?",
                    (_now(), row["run_id"]))
                conn.execute(
                    "UPDATE cognition_goal_proposals SET status='needs_review',"
                    "resolved_at=? WHERE proposal_id=? AND status='running'",
                    (_now(), row["proposal_id"]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return len(rows)

    def _claim(self) -> Optional[dict]:
        conn = self.store._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Existing BEAN cognition proposes goals. Only explicit registered
            # internal operations can execute. Others remain in the ledger.
            eligible_actions = tuple(sorted(self.actions))
            placeholders = ",".join("?" for _ in eligible_actions)
            rows = conn.execute(
                "SELECT * FROM cognition_goal_proposals "
                "WHERE status='pending' AND approval_required='none' "
                f"AND action_type IN ({placeholders}) "
                "ORDER BY priority,id", eligible_actions
            )
            candidates = []
            admission_decisions = {}
            for row in rows:
                action = row["action_type"]
                if action not in self.actions:
                    continue
                # An explicit experiment context isolates outcome histories.
                # Untagged goals retain the original pooled policy unchanged.
                # No model-generated free-text goal_state is treated as a
                # validated equivalence class for transfer.
                try:
                    detail = json.loads(row["action_detail"] or "null")
                except (TypeError, ValueError):
                    detail = None
                # Malformed action details must never be claimed: a later
                # json.loads after the atomic commit would strand a run in
                # 'running' without an executable handler invocation.
                if detail is None and row["action_detail"] not in (None, "", "null"):
                    continue
                if self._plan_wait(row["proposal_id"], detail) is not None:
                    continue
                # Defer before atomic claiming: no run receipt, failed attempt,
                # or recovery-plan churn for resource pressure.
                if not self._admit(detail, admission_decisions):
                    continue
                plan = goal_plan(detail, row["proposal_id"])
                context = detail.get("learning_context") if isinstance(detail, dict) else None
                scoped = (isinstance(context, str) and 0 < len(context) <= 128
                          and context.isascii() and
                          all(c.isalnum() or c in "._:-" for c in context))
                if scoped:
                    stats = conn.execute(
                        "SELECT COUNT(*) AS tries,"
                        "SUM(CASE WHEN (CASE WHEN json_valid(f.verdict_json) THEN json_extract(f.verdict_json,'$.correct') ELSE NULL END)=1 THEN 1 ELSE 0 END) AS good,"
                        "SUM(CASE WHEN (CASE WHEN json_valid(f.verdict_json) THEN json_extract(f.verdict_json,'$.correct') ELSE NULL END)=0 THEN 1 ELSE 0 END) AS bad "
                        "FROM bean_goal_runs AS r "
                        "JOIN cognition_goal_proposals AS p "
                        "ON p.proposal_id=r.proposal_id "
                        "LEFT JOIN bean_goal_feedback AS f ON f.run_id=r.run_id "
                        "WHERE r.action_type=? AND json_valid(p.action_detail) "
                        "AND json_extract(p.action_detail,'$.learning_context')=?",
                        (action, context)
                    ).fetchone()
                else:
                    stats = conn.execute(
                        "SELECT COUNT(*) AS tries,"
                        "SUM(CASE WHEN (CASE WHEN json_valid(f.verdict_json) THEN json_extract(f.verdict_json,'$.correct') ELSE NULL END)=1 THEN 1 ELSE 0 END) AS good,"
                        "SUM(CASE WHEN (CASE WHEN json_valid(f.verdict_json) THEN json_extract(f.verdict_json,'$.correct') ELSE NULL END)=0 THEN 1 ELSE 0 END) AS bad "
                        "FROM bean_goal_runs AS r "
                        "LEFT JOIN bean_goal_feedback AS f ON f.run_id=r.run_id "
                        "WHERE r.action_type=?", (action,)
                    ).fetchone()
                tries, good, bad = (stats["tries"] or 0,
                                    stats["good"] or 0, stats["bad"] or 0)
                usable = good + bad
                novelty = 8.0 / math.sqrt(1 + tries)
                observed = 2.0 * (good - bad) / usable if usable else 0.0
                priority = max(1, min(9, int(row["priority"])))
                # A priority step costs 8 points, the same as maximum novelty.
                # Repeated independently recorded failures can therefore
                # eventually favor a fresh, slightly lower-priority action.
                # Unknown and unverified results remain unrewarded.
                score = -8.0 * priority + novelty + observed
                candidates.append((score, -int(row["id"]), row, {
                    "policy": "priority_novelty_observed_outcomes_v2",
                    "priority": priority, "prior_attempts": tries,
                    "observed_successes": good, "observed_failures": bad,
                    "unknown_not_rewarded": True,
                    "only_independently_scored_outcomes_rewarded": True,
                    "selection_score": round(score, 6),
                    "outcome_scope": "explicit_context" if scoped else "pooled",
                    "context_sha256": (hashlib.sha256(context.encode()).hexdigest()
                                       if scoped else None),
                    **({"goal_plan": dict(plan)} if plan is not None else {}),
                }))
                # Bound scored candidates, not blocked steps: a long queue of
                # waiting plans must not starve an otherwise executable goal.
                if len(candidates) == 100:
                    break
            if not candidates:
                conn.commit()
                return None
            _, _, row, decision = max(candidates, key=lambda x: (x[0], x[1]))
            run_id = str(uuid.uuid4())
            claimed = conn.execute(
                "UPDATE cognition_goal_proposals SET status='running' "
                "WHERE proposal_id=? AND status='pending'",
                (row["proposal_id"],))
            if claimed.rowcount != 1:
                raise RuntimeError("goal changed during atomic claim")
            conn.execute(
                "INSERT INTO bean_goal_runs "
                "(run_id,proposal_id,action_type,started_at,state,decision_json) "
                "VALUES (?,?,?,?,'running',?)",
                (run_id, row["proposal_id"], row["action_type"], _now(),
                 json.dumps(decision, sort_keys=True)))
            conn.commit()
            return {"run_id": run_id, "proposal_id": row["proposal_id"],
                    "action_type": row["action_type"],
                    "motivation": row["motivation"],
                    "goal_state": row["goal_state"],
                    "action_detail": json.loads(row["action_detail"] or "null"),
                    "decision": decision}
        except Exception:
            conn.rollback()
            raise

    def _plan_wait(self, proposal_id: str, detail) -> Optional[dict]:
        try:
            plan = goal_plan(detail, proposal_id)
        except ValueError:
            return {"reason": "invalid_goal_plan"}
        if plan is None or plan["step"] == 0:
            return None
        predecessor = plan_proposal_id(plan["id"], plan["step"] - 1)
        row = self.store.fetchone(
            "SELECT status,action_detail FROM cognition_goal_proposals WHERE proposal_id=?",
            (predecessor,))
        # A status alone is insufficient if the predecessor's plan metadata
        # was damaged. Never release an orphan or a different plan's step.
        try:
            previous = goal_plan(json.loads(row["action_detail"]), predecessor) if row else None
        except (TypeError, ValueError):
            previous = None
        if (previous is None or previous["steps"] != plan["steps"]
                or row["status"] != "completed"):
            return {"reason": "prerequisite_not_completed",
                    "prerequisite_id": predecessor,
                    "prerequisite_status": row["status"] if row else "unknown"}
        return None

    def plan_status(self, plan_id: str) -> dict:
        """Read persisted progress; missing evidence never becomes completion."""
        first_id = plan_proposal_id(plan_id, 0)
        first = self.store.fetchone(
            "SELECT action_detail FROM cognition_goal_proposals WHERE proposal_id=?",
            (first_id,))
        try:
            plan = goal_plan(json.loads(first["action_detail"]), first_id) if first else None
        except (TypeError, ValueError):
            plan = None
        if plan is None:
            return {"plan_id": plan_id, "status": "unknown", "steps": []}
        steps = []
        for i in range(plan["steps"]):
            pid = plan_proposal_id(plan_id, i)
            row = self.store.fetchone(
                "SELECT status,action_detail FROM cognition_goal_proposals WHERE proposal_id=?",
                (pid,))
            try:
                metadata = goal_plan(json.loads(row["action_detail"]), pid) if row else None
            except (TypeError, ValueError):
                metadata = None
            valid = metadata is not None and metadata["steps"] == plan["steps"]
            steps.append({"step": i, "proposal_id": pid,
                          "status": row["status"] if valid else "unknown"})
        states = {s["status"] for s in steps}
        status = next((s for s in ("unknown", "failed", "needs_review", "needs_evidence", "running")
                       if s in states), "completed" if states == {"completed"} else "pending")
        return {"plan_id": plan_id, "status": status, "steps": steps}

    def _finish(self, goal: dict, result=None, error=None) -> dict:
        state = "failed" if error is not None else TaskEngine._outcome(result)
        if state not in ("success", "n/a", "failed", "unknown"):
            state = "unknown"
        new_status = {"success": "completed", "n/a": "needs_evidence",
                      "failed": "failed", "unknown": "needs_review"}[state]
        # Never truncate JSON in the middle of a token: the durable outcome
        # must remain parseable after restart. Oversized output is represented
        # by a compact, explicit evidence-gap envelope, not invented detail.
        payload = None
        result_truncated = False
        if result is not None:
            encoded = json.dumps(result, default=str, ensure_ascii=False)
            if len(encoded.encode("utf-8")) > 8192:
                result_truncated = True
                payload = json.dumps({
                    "schema": "bean.goal.result_truncated.v1",
                    "truncated": True,
                    "original_utf8_bytes": len(encoded.encode("utf-8")),
                    "original_sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
                }, sort_keys=True)
            else:
                payload = encoded
        conn = self.store._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "UPDATE bean_goal_runs SET state=?,finished_at=?,result_json=?,error=? "
                "WHERE run_id=? AND state='running'",
                (state, _now(), payload, repr(error)[:1000] if error else None,
                 goal["run_id"]))
            conn.execute(
                "UPDATE cognition_goal_proposals SET status=?,resolved_at=? "
                "WHERE proposal_id=? AND status='running'",
                (new_status, _now(), goal["proposal_id"]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        receipt = {"run_id": goal["run_id"], "proposal_id": goal["proposal_id"],
                   "action_type": goal["action_type"], "status": state,
                   "proposal_status": new_status, "decision": goal["decision"],
                   "model_weights_trained": False,
                   "independent_outcome_verified": False,
                   "result_truncated": result_truncated,
                   # Hash the exact JSON persisted in bean_goal_runs.result_json.
                   # The event sink can verify this receipt without copying
                   # potentially sensitive action outputs into the event log.
                   "result_sha256": (hashlib.sha256(payload.encode("utf-8")).hexdigest()
                                     if payload is not None else None)}
        try:
            self.event_sink(receipt)
        except Exception:
            pass  # Durable SQLite receipt is authoritative; do not replay.
        return receipt

    def poll_due(self, *, max_goals: int = 1) -> list[dict]:
        if type(max_goals) is not int or not 1 <= max_goals <= 5:
            raise ValueError("max_goals must be 1..5")
        outcomes = []
        for _ in range(max_goals):
            goal = self._claim()
            if goal is None:
                break
            try:
                result = self.actions[goal["action_type"]](goal)
                error = None
            except Exception as exc:
                result, error = None, exc
            # An error persisting a receipt must remain visible; do not
            # mistake a storage failure for a second failed agent action.
            outcomes.append(self._finish(goal, result=result, error=error))
        return outcomes

    def snapshot(self) -> dict:
        """Compact observable progress, not a fabricated intelligence score."""
        pending = self.store.fetchone(
            "SELECT COUNT(*) AS n FROM cognition_goal_proposals "
            "WHERE status='pending' AND approval_required='none'"
        )
        recent = self.store.fetchall(
            "SELECT proposal_id,action_type,state,started_at,finished_at "
            "FROM bean_goal_runs ORDER BY started_at DESC LIMIT 5"
        )
        return {"enabled": True, "pending_unresolved": pending["n"],
                "recent": [dict(item) for item in recent],
                "outcomes_are_execution_receipts": True,
                "engineering_admission": dict(self.admission_observations)}

    def audit_receipts(self, limit: int = 100) -> list[dict]:
        """Verify persisted execution evidence without replaying any action.

        A hash verifies that the stored result matches the reported digest;
        it does not establish that the action's outcome was independently
        correct. Interrupted and unverified results remain unknown.
        """
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be 1..1000")
        rows = self.store.fetchall(
            "SELECT run_id,proposal_id,state,decision_json,result_json "
            "FROM bean_goal_runs ORDER BY started_at DESC LIMIT ?", (limit,))
        audits = []
        for row in rows:
            result = row["result_json"]
            digest = (hashlib.sha256(result.encode("utf-8")).hexdigest()
                      if isinstance(result, str) else None)
            try:
                parsed = json.loads(result) if result is not None else None
                valid_json = True
            except (TypeError, ValueError):
                parsed, valid_json = None, False
            truncated = (isinstance(parsed, dict) and
                         parsed.get("schema") == "bean.goal.result_truncated.v1")
            audits.append({
                "run_id": row["run_id"], "proposal_id": row["proposal_id"],
                "state": row["state"], "result_sha256": digest,
                "result_json_valid": valid_json,
                "result_truncated": truncated,
                "has_result": result is not None,
                "independent_outcome_verified": False,
            })
        return audits


    def evaluate_run(self, run_id: str, evaluator: Callable[[dict], dict]) -> dict:
        """Independently score a completed goal from durable evidence, never replay it.

        The host supplies a separate evaluator. Its verdict is stored alongside
        the execution receipt, not substituted for the execution outcome.
        """
        if not isinstance(run_id, str) or not run_id or not callable(evaluator):
            raise ValueError("run_id and evaluator required")
        row = self.store.fetchone(
            "SELECT run_id,proposal_id,action_type,state,result_json "
            "FROM bean_goal_runs WHERE run_id=?", (run_id,))
        if row is None or row["state"] == "running":
            raise ValueError("run must exist and be finished")
        raw = row["result_json"]
        try:
            result = json.loads(raw) if raw is not None else None
        except (TypeError, ValueError):
            result = None
        # Incomplete or truncated evidence is not independently scoreable.
        # Reject before invoking an external evaluator or creating feedback.
        if (raw is None or result is None or
                (isinstance(result, dict) and
                 result.get("schema") == "bean.goal.result_truncated.v1")):
            raise ValueError("complete parseable result required for evaluation")
        evidence = {"run_id": run_id, "proposal_id": row["proposal_id"],
                    "action_type": row["action_type"], "state": row["state"],
                    "result": result, "result_json_valid": raw is None or result is not None,
                    "result_sha256": hashlib.sha256(raw.encode()).hexdigest() if raw is not None else None}
        # Incomplete receipts cannot substantiate an independent correctness verdict.
        if raw is None or result is None or (
            isinstance(result, dict)
            and result.get('schema') == 'bean.goal.result_truncated.v1'
        ):
            raise ValueError("run has no complete parseable result evidence")
        verdict = evaluator(dict(evidence))
        if not isinstance(verdict, dict) or type(verdict.get("correct")) is not bool:
            raise ValueError("evaluator must return a dict with boolean correct")
        # Persist a bounded, canonical verdict without trusting model prose as a score.
        compact = {"correct": verdict["correct"],
                   "evaluator": str(verdict.get("evaluator", "external"))[:128],
                   "reason": str(verdict.get("reason", ""))[:1024]}
        encoded = json.dumps(compact, sort_keys=True, ensure_ascii=False)
        conn = self.store._conn()
        conn.execute("""CREATE TABLE IF NOT EXISTS bean_goal_feedback (
            run_id TEXT PRIMARY KEY REFERENCES bean_goal_runs(run_id),
            evaluated_at TEXT NOT NULL, result_sha256 TEXT,
            verdict_json TEXT NOT NULL, verdict_sha256 TEXT NOT NULL)""")
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Bind feedback to the exact evidence seen by the evaluator.
            current = conn.execute(
                "SELECT proposal_id,action_type,state,result_json "
                "FROM bean_goal_runs WHERE run_id=?", (run_id,)).fetchone()
            if (current is None or current["proposal_id"] != evidence["proposal_id"]
                    or current["action_type"] != evidence["action_type"]
                    or current["state"] != evidence["state"]
                    or current["result_json"] != raw):
                raise ValueError("execution evidence changed during evaluation")
            conn.execute("INSERT INTO bean_goal_feedback VALUES (?,?,?,?,?)",
                         (run_id, _now(), evidence["result_sha256"], encoded,
                          hashlib.sha256(encoded.encode()).hexdigest()))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return {"run_id": run_id, **compact,
                "verdict_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
                "execution_state_unchanged": True}

    def history(self, limit: int = 20) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("limit must be 1..200")
        return [dict(row) for row in self.store.fetchall(
            "SELECT * FROM bean_goal_runs ORDER BY started_at DESC LIMIT ?",
            (limit,))]
