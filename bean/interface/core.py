"""BEAN Core Interface v1: ASK, TELL and KNOW over the one persistent BEAN Core.

Every authorized application (AXIOM, EZ CAD, EZ CAM, EZ FEA, Claude, ChatGPT, ...) talks to the SAME Core:
one Core SQLite store (event spine, world claims, Brain 0.13 hypotheses, Uncertainty Garden, wisdom,
relationship trust, self-knowledge) and one MethodSelector journal (the existing decision learner).
Nothing here is a new brain, memory or learner; this module only connects them.

* ASK   — "here is my situation and my options": BEAN chooses, states its confidence and reasons, and may
          request missing information, point at open investigations, or say it is choosing partly to learn.
* TELL  — "here is what happened, and who says so": the outcome is recorded against the decision, BEAN's
          self-knowledge re-syncs (investigation, self-correction, patterns), and the learning is reported.
* KNOW  — "what do you know?": beliefs about a topic, or BEAN's agenda (decisions awaiting outcomes, open
          questions, information it needs), or the full trace of one decision.

Each decision has a persistent id (``dec_…``) linking situation → prediction → choice → outcome →
feedback source → resulting learning, in the Core store and the selector journal, across restarts.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..cognition.self_knowledge import SelfKnowledge, wilson
from ..learning.method_selection import ASK, MethodSelector
from ..memory.event_logger import EventType, Source, log_event
from ..memory.identity import bootstrap_identity
from ..memory.session import begin_session
from ..memory.store import get_store, init_store
from ..relationship.trust_model import TrustModel

INTERFACE = "bean.core/1"
VERSION = "1.0.0"
MAX_TEXT = 200
MAX_KEYS = 32

DECISIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS core_decisions (
    decision_id TEXT PRIMARY KEY,
    app TEXT NOT NULL,
    task_kind TEXT NOT NULL,
    situation_json TEXT NOT NULL,
    options_json TEXT NOT NULL,
    stakes_json TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    chosen TEXT NOT NULL,
    exploring INTEGER NOT NULL,
    request_ref TEXT,
    session_uuid TEXT NOT NULL,
    asked_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'awaiting_outcome',
    outcome_json TEXT,
    feedback_source TEXT,
    told_by TEXT,
    told_at TEXT,
    learning_json TEXT,
    reports_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS core_decisions_app ON core_decisions(app, status);
CREATE INDEX IF NOT EXISTS core_decisions_kind ON core_decisions(task_kind);
CREATE TABLE IF NOT EXISTS core_apps (
    app TEXT PRIMARY KEY,
    token_sha256 TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    note TEXT
);
"""


class InterfaceError(ValueError):
    """A request that BEAN refuses, with a stable machine-readable code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value, field, limit=MAX_TEXT):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or any(ord(c) < 32 for c in value):
        raise InterfaceError("invalid_field", f"{field} must be 1..{limit} printable characters")
    return value.strip()


def _ident(value, field):
    v = _text(value, field, 80)
    if not all(c.isalnum() or c in "-_.:" for c in v):
        raise InterfaceError("invalid_field", f"{field} may contain letters, digits and - _ . : only")
    return v


def _scalars(value, field):
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > MAX_KEYS:
        raise InterfaceError("invalid_field", f"{field} must be an object with at most {MAX_KEYS} keys")
    out = {}
    for k, v in value.items():
        _ident(k, f"{field} key")
        if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
            out[k] = v
        elif isinstance(v, str):
            out[k] = _text(v, f"{field}.{k}")
        else:
            raise InterfaceError("invalid_field", f"{field}.{k} must be a string, number, boolean or null")
    return dict(sorted(out.items()))


@contextlib.contextmanager
def _file_lock(path):
    """Cross-process exclusive lock, so several processes can share one Core safely."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as fh:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)


class BeanCore:
    """The universal interface to the one BEAN Core.

    ``home`` holds ``core.sqlite3`` (the Core store) and ``selector.sqlite`` (the decision learner's journal),
    unless explicit paths are given. A host that already runs BEAN (``bean_run.py``) passes its live
    ``selector`` and ``self_knowledge`` and ``attach_store=True`` so nothing is duplicated.
    """

    def __init__(self, home=None, *, core_db=None, selector_db=None, attach_store=False, selector=None,
                 self_knowledge=None, analogy=True, self_correct=True, seed=0, session_uuid=None):
        home = Path(home or os.environ.get("BEAN_CORE_HOME") or Path.home() / ".bean_core").expanduser()
        self.home = home
        self.core_db = Path(core_db) if core_db else home / "core.sqlite3"
        self.selector_db = Path(selector_db) if selector_db else home / "selector.sqlite"
        self._lock = threading.RLock()
        self._lockfile = self.selector_db.with_suffix(".lock")
        home.mkdir(parents=True, exist_ok=True)
        if not attach_store:
            try:
                current = get_store()
                same = Path(current.db_path).resolve() == self.core_db.resolve()
            except Exception:  # no store yet in this process
                same = False
            if not same:
                init_store(str(self.core_db))
        self.store = get_store()
        conn = self.store._conn()
        conn.executescript(DECISIONS_SCHEMA)
        conn.commit()
        if session_uuid:                                     # a host that already runs BEAN keeps its session
            self.session_uuid = session_uuid
        else:
            bootstrap_identity()
            self.session_uuid = begin_session()
        self._owns_selector = selector is None
        self._analogy, self._seed = analogy, seed
        self.selector = selector or self._open_selector()
        self.trust = TrustModel()
        self.sk = self_knowledge or SelfKnowledge(
            {"selector": self.selector_db}, selector=self.selector if self_correct else None,
            trust_model=self.trust if self_correct else None, self_correct=self_correct,
            generalize=self_correct, use_patterns=self_correct)
        self._journal_mark = self._journal_count()

    # ------------------------------------------------------------ plumbing
    def _open_selector(self):
        return MethodSelector(self.selector_db, seed=self._seed, court=True, analogy=self._analogy,
                              analogy_relevance=self._analogy)

    def _journal_count(self):
        import sqlite3
        if not self.selector_db.exists():
            return 0
        con = sqlite3.connect(self.selector_db.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            return sum(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables
                       if not t.startswith("sqlite_"))
        finally:
            con.close()

    @contextlib.contextmanager
    def _exclusive(self):
        """Serialize writers across threads and processes; reload if another process changed the learner."""
        with self._lock, _file_lock(self._lockfile):
            if self._owns_selector and self._journal_count() != self._journal_mark:
                self.selector.close()
                self.selector = self._open_selector()
                if self.sk.selector is not None:
                    self.sk.selector = self.selector
            yield
            self._journal_mark = self._journal_count()

    def close(self):
        if self._owns_selector:
            self.selector.close()

    # ------------------------------------------------------------ apps
    def register_app(self, app, note=""):
        """Authorize an application. Returns its bearer token ONCE; only a hash is stored."""
        app = _ident(app, "app")
        token = secrets.token_urlsafe(32)
        conn = self.store._conn()
        conn.execute("INSERT OR REPLACE INTO core_apps(app, token_sha256, registered_at, note) VALUES (?,?,?,?)",
                     (app, hashlib.sha256(token.encode()).hexdigest(), _now(), note[:200]))
        conn.commit()
        log_event(self.session_uuid, EventType.CONFIG_CHANGE, f"Application '{app}' authorized for the Core interface.",
                  Source.SYSTEM, subtype="core.app_registered", data={"app": app, "interface": INTERFACE})
        return token

    def apps(self):
        return [dict(r) for r in self.store._conn().execute(
            "SELECT app, registered_at, note FROM core_apps ORDER BY app").fetchall()]

    def app_for_token(self, token):
        if not isinstance(token, str) or not token:
            return None
        row = self.store._conn().execute("SELECT app FROM core_apps WHERE token_sha256=?",
                                         (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        return row[0] if row else None

    def _authorized(self, app):
        app = _ident(app, "app")
        if not self.store._conn().execute("SELECT 1 FROM core_apps WHERE app=?", (app,)).fetchone():
            raise InterfaceError("unauthorized_app", f"application '{app}' is not registered with this Core")
        return app

    # ------------------------------------------------------------ ASK
    def ask(self, app, *, task_kind, situation, options, stakes=None, description=None, explore=True,
            request_ref=None):
        """Choose among ``options`` ({method: declared cost, or None for asking a person}) for this situation.

        ``stakes``: {"success": value of a correct result, "failure": value of a wrong one (negative)}.
        ``description``: what this kind of task looks like, before any outcome (enables analogy).
        """
        app = self._authorized(app)
        kind = _ident(task_kind, "task_kind")
        ctx = _scalars(situation, "situation")
        if not isinstance(options, dict) or not 1 <= len(options) <= 16:
            raise InterfaceError("invalid_field", "options must map 1..16 method names to costs")
        opts = {}
        for m, c in options.items():
            m = ASK if m == ASK else _ident(m, "option")
            if (m != ASK or c is not None) and (isinstance(c, bool) or not isinstance(c, (int, float)) or c < 0):
                raise InterfaceError("invalid_field", f"cost of {m} must be a non-negative number")
            opts[m] = None if c is None else float(c)          # "ask": cost of escalating to a person (or null)
        stakes = stakes or {}
        win = float(stakes.get("success", self.selector.correct))
        lose = float(stakes.get("failure", self.selector.wrong))
        if not win > lose:
            raise InterfaceError("invalid_field", "stakes.success must exceed stakes.failure")
        desc = _scalars(description, "description") if description else None
        with self._exclusive():
            if desc:
                self.selector.describe(kind, desc)
            plan = self.selector.predict(ctx, opts, family=kind)
            for m, info in plan["methods"].items():         # re-score with this decision's stakes
                if m == ASK:
                    info["cost"] = opts[ASK] or 0.0
                    info["expected_utility"] = -info["cost"]
                else:
                    info["expected_utility"] = info["p_success"] * win + (1 - info["p_success"]) * lose - info["cost"]
            best = max(plan["methods"], key=lambda m: (plan["methods"][m]["expected_utility"], -list(opts).index(m)))
            plan["best"] = best
            chosen = best
            if explore:
                sampled = {}
                for m, info in plan["methods"].items():
                    if m == ASK:
                        sampled[m] = -(opts[ASK] or 0.0)
                    else:
                        p = self.selector.rng.betavariate(info["alpha"], info["beta"])
                        sampled[m] = p * win + (1 - p) * lose - info["cost"]
                chosen = max(sampled, key=lambda m: (sampled[m], -list(opts).index(m)))
                plan["thompson"] = sampled
            decision_id = "dec_" + uuid.uuid4().hex[:24]
            info = plan["methods"][chosen]
            proactive = self._proactive(kind, ctx, plan, chosen, best, desc)
            conn = self.store._conn()
            conn.execute(
                "INSERT INTO core_decisions(decision_id, app, task_kind, situation_json, options_json, stakes_json,"
                " plan_json, chosen, exploring, request_ref, session_uuid, asked_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (decision_id, app, kind, json.dumps(ctx, sort_keys=True), json.dumps(opts, sort_keys=True),
                 json.dumps({"success": win, "failure": lose}), json.dumps(plan, sort_keys=True, default=str),
                 chosen, int(chosen != best), request_ref and _text(request_ref, "request_ref"), self.session_uuid,
                 _now()))
            conn.commit()
            log_event(self.session_uuid, EventType.OBSERVATION,
                      f"{app} asked how to handle a {kind} task; I chose {chosen}"
                      + (f" (p={info['p_success']:.2f})" if info.get("p_success") is not None else "")
                      + (" partly to learn." if chosen != best else "."),
                      Source.SYSTEM, subtype="core.ask",
                      data={"interface": INTERFACE, "decision_id": decision_id, "app": app, "task_kind": kind,
                            "situation": ctx, "chosen": chosen, "best": best,
                            "p_success": info.get("p_success")})
        return {"interface": INTERFACE, "decision_id": decision_id, "task_kind": kind,
                "choice": self._describe_choice(chosen, info),
                "alternatives": [self._describe_choice(m, i) for m, i in plan["methods"].items() if m != chosen],
                "reasons": self._reasons(kind, chosen, best, info, plan),
                **proactive}

    @staticmethod
    def _describe_choice(method, info):
        out = {"method": method, "expected_utility": round(info["expected_utility"], 4),
               "cost": round(info.get("cost", 0.0), 4)}
        if method != ASK:
            p, n = info["p_success"], info.get("family_context_trials", 0)
            out.update({"p_success": round(p, 4), "evidence_in_this_kind": n,
                        "analogy": info.get("analogy")})
        return out

    def _reasons(self, kind, chosen, best, info, plan=None):
        r = []
        if chosen == ASK:
            others = {m: i for m, i in (plan or {}).get("methods", {}).items() if m != ASK}
            if others:
                top = max(others, key=lambda m: others[m]["expected_utility"])
                t = others[top]
                r.append(f"Escalating: the best method, {top}, has estimated success {t['p_success']:.2f} from "
                         f"{t.get('family_context_trials', 0)} verified outcome(s) here (expected value "
                         f"{t['expected_utility']:.1f}), below the cost of asking a person "
                         f"({-plan['methods'][ASK]['expected_utility']:.1f}).")
            else:
                r.append("No method is offered; asking a person.")
        else:
            n = info.get("family_context_trials", 0)
            r.append(f"{chosen}: estimated success {info['p_success']:.2f} from {n} verified outcome(s) in {kind} "
                     "and related experience.")
            a = info.get("analogy")
            if a and a.get("kind") == "outcome":
                r.append(f"This kind of task has behaved like '{a['family']}' (Bayes factor {a['bayes_factor']}).")
            elif a and a.get("kind") == "structural":
                r.append(f"Its description matches {', '.join(a['families'])} on the features that have proven to "
                         f"matter ({', '.join(a['relevant_features'] or [])})." if a.get("relevant_features") else
                         f"Its description matches {', '.join(a['families'])}.")
        if chosen != best:
            r.append(f"The best estimate is {best}; I am choosing {chosen} partly to learn (Thompson sampling).")
        for rv in self.selector.revisions:
            if rv["family"] in (kind, "*") and rv["kind"] == "distrust_source":
                r.append(f"I set aside reports from '{rv['source']}' here: {rv['reason']}")
            if rv["family"] == kind and rv["kind"] == "forget_before" and rv["method"] == chosen:
                r.append(f"Earlier outcomes of {chosen} here no longer describe the situation: {rv['reason']}")
        return r

    def _proactive(self, kind, ctx, plan, chosen, best, desc):
        """What BEAN asks for, investigates or wants to learn, alongside its answer."""
        needs, investigations, learning = [], [], []
        seen = set()
        for (m, k, f) in self.selector.ctxfam:
            if f == kind:
                seen.update(json.loads(k).keys())
        missing = sorted(seen - set(ctx))
        if missing:
            needs.append({"kind": "missing_situation", "fields": missing,
                          "why": f"Earlier {kind} tasks described these; without them I pool unlike cases."})
        if self.selector.analogy and kind not in self.selector.descriptions and not desc:
            rel = [f for f, v in self.selector.relevant_features().items() if v["relevant"]]
            if rel:
                needs.append({"kind": "describe_task_kind", "fields": rel,
                              "why": "These description features have predicted outcomes in other kinds of task; "
                                     "with them I can borrow the right experience before the first outcome."})
        if chosen == ASK:
            graded = [m for m in plan["methods"] if m != ASK]
            needs.append({"kind": "answer_and_grades", "methods": graded,
                          "why": "When the person answers, tell me whether each method would have been right "
                                 "(TELL shadow); I keep learning while asking."})
        from ..cognition.uncertainty_garden import UncertaintyGarden
        for q in UncertaintyGarden().open_uncertainties():
            if f".{kind}" in q.get("question", "") or kind in q.get("question", ""):
                investigations.append({"uncertainty_id": q["uncertainty_id"], "question": q["question"][:300],
                                       "what_would_resolve_it": q.get("what_would_resolve_it", "")[:300]})
        for c in self.sk.models.get_all_active():
            if c.key.startswith("self.competence.") and c.key.endswith(f".{kind}") and c.notes == \
                    "evidence_level=contradicted":
                v = c.parsed_value()
                if len(v.get("by_source", {})) < 2:
                    needs.append({"kind": "independent_check", "method": v.get("method"),
                                  "why": "My belief about this method here is contradicted and only one feedback "
                                         "source has reported; a second, independent check would let me tell a "
                                         "wrong label from a real failure."})
        info = plan["methods"].get(chosen, {})
        if chosen != ASK and info.get("family_context_trials", 0) < 5:
            learning.append({"kind": "few_outcomes", "method": chosen,
                             "why": f"I have {info.get('family_context_trials', 0)} verified outcome(s) of {chosen} in {kind}; "
                                    "please TELL me how this one turns out."})
        if chosen != best:
            gap = plan["methods"][best]["expected_utility"] - info.get("expected_utility", 0.0)
            learning.append({"kind": "exploring", "method": chosen, "expected_cost_of_learning": round(gap, 4)})
        return {"needs": needs, "investigations": investigations[:5], "learning_opportunities": learning}

    # ------------------------------------------------------------ TELL
    def tell(self, app, *, decision_id, success=None, source=None, cost=None, shadow=None, evidence_refs=(),
             note=None):
        """Report what happened. ``success``: did the chosen method give a correct result (None when BEAN asked
        a person). ``source``: who judged it (defaults to the app). ``shadow``: {method: bool} grades of methods
        not used, when BEAN asked. One outcome per decision; later reports by other sources are kept as reports."""
        app = self._authorized(app)
        did = _ident(decision_id, "decision_id")
        src = _ident(source, "source") if source else app
        refs = [_text(r, "evidence_ref", 300) for r in (evidence_refs or [])][:12]
        with self._exclusive():
            row = self.store._conn().execute("SELECT * FROM core_decisions WHERE decision_id=?", (did,)).fetchone()
            if row is None:
                raise InterfaceError("unknown_decision", f"no decision {did}")
            chosen = row["chosen"]
            if chosen != ASK and type(success) is not bool:
                raise InterfaceError("invalid_field", "success must be true or false for an answering method")
            if chosen == ASK and success is not None:
                raise InterfaceError("invalid_field", "BEAN asked a person here: report grades in shadow instead")
            if shadow is not None:
                if chosen != ASK or not isinstance(shadow, dict) or \
                        any(m not in json.loads(row["options_json"]) or m == ASK or type(v) is not bool
                            for m, v in shadow.items()):
                    raise InterfaceError("invalid_field", "shadow grades are booleans for offered methods, only "
                                                          "when BEAN asked a person")
            report = {"app": app, "source": src, "success": success, "shadow": shadow, "evidence_refs": refs,
                      "note": note and _text(note, "note", 500), "at": _now()}
            if row["status"] == "outcome_recorded":
                reports = json.loads(row["reports_json"])
                agrees = json.loads(row["outcome_json"]).get("success") == success
                reports.append({**report, "agrees_with_recorded_outcome": agrees})
                self.store._conn().execute("UPDATE core_decisions SET reports_json=? WHERE decision_id=?",
                                           (json.dumps(reports), did))
                self.store._conn().commit()
                log_event(self.session_uuid, EventType.OBSERVATION if agrees else EventType.WARNING,
                          f"An additional report on {did} from {src} {'agrees' if agrees else 'DISAGREES'} with "
                          "the recorded outcome.", Source.SYSTEM, subtype="core.tell.report",
                          data={"interface": INTERFACE, "decision_id": did, **report})
                return {"interface": INTERFACE, "decision_id": did, "recorded": False, "additional_report": True,
                        "agrees_with_recorded_outcome": agrees}
            ctx = json.loads(row["situation_json"])
            plan = json.loads(row["plan_json"])
            stakes = json.loads(row["stakes_json"])
            kind = row["task_kind"]
            spent = float(cost) if cost is not None else float(plan["methods"][chosen].get("cost", 0.0))
            reward = (0.0 if success is None else (stakes["success"] if success else stakes["failure"])) - spent
            before = self._belief(chosen, ctx, kind)
            digest_before = self.selector.digest()
            rec = self.selector.record(trial_id=did, context=ctx, method=chosen, family=kind, correct=success,
                                       cost=spent, reward=reward, predicted=plan, feedback_source=src,
                                       shadow=shadow)
            sync = self.sk.sync(self.session_uuid)
            after = self._belief(chosen, ctx, kind)
            learning = {
                "selector_recorded": rec.get("recorded", False),
                "belief_before": before, "belief_after": after,
                "selector_digest_before": digest_before, "selector_digest_after": self.selector.digest(),
                "journal_tip": rec.get("journal_tip"),
                "self_knowledge_changes": [{"key": c["key"], "level": c["level"], "was": c.get("previous_level")}
                                           for c in sync.get("changed", [])],
                "actions": sync.get("actions", []),
                "conflict_filed": rec.get("conflict"),
            }
            outcome = {"success": success, "reward": reward, "cost": spent, "shadow": shadow}
            conn = self.store._conn()
            conn.execute("UPDATE core_decisions SET status='outcome_recorded', outcome_json=?, feedback_source=?,"
                         " told_by=?, told_at=?, learning_json=?, reports_json=? WHERE decision_id=?",
                         (json.dumps(outcome), src, app, _now(), json.dumps(learning, default=str),
                          json.dumps([report]), did))
            conn.commit()
            log_event(self.session_uuid, EventType.FACT_LEARNED,
                      f"{app} reported {did}: {chosen} on {kind} "
                      + ("asked a person" if success is None else ("succeeded" if success else "failed"))
                      + f" (judged by {src}). My estimate moved "
                      + (f"{before['p_success']:.2f} → {after['p_success']:.2f}." if before and after else "."),
                      Source.SYSTEM, subtype="core.tell",
                      data={"interface": INTERFACE, "decision_id": did, "app": app, "source": src,
                            "outcome": outcome, "evidence_refs": refs,
                            "self_knowledge_changes": learning["self_knowledge_changes"],
                            "actions": learning["actions"]})
        return {"interface": INTERFACE, "decision_id": did, "recorded": True, "learning": learning,
                "follow_up": self._proactive(kind, ctx, plan, chosen, plan["best"], None)}

    def _belief(self, method, ctx, kind):
        if method == ASK:
            return None
        post = self.selector.posterior(method, ctx, kind)
        return {"method": method, "p_success": round(post["p_success"], 4),
                "evidence_in_this_kind": post.get("family_context_trials", 0)}

    # ------------------------------------------------------------ KNOW
    def know(self, app, *, topic=None, decision_id=None):
        """What BEAN knows: the trace of one decision, beliefs about a topic, or (neither) its agenda."""
        app = self._authorized(app)
        if decision_id:
            return self.trace(_ident(decision_id, "decision_id"))
        if topic:
            ans = self.sk.query(_text(topic, "topic"))
            return {"interface": INTERFACE, "topic": topic, **ans}
        return self.agenda(app)

    def trace(self, decision_id):
        row = self.store._conn().execute("SELECT * FROM core_decisions WHERE decision_id=?", (decision_id,)).fetchone()
        if row is None:
            raise InterfaceError("unknown_decision", f"no decision {decision_id}")
        events = [dict(e) for e in self.store._conn().execute(
            "SELECT event_uuid, event_type, subtype, summary, session_uuid, created_at FROM events "
            "WHERE subtype LIKE 'core.%' AND data LIKE ? ORDER BY id", (f'%"{decision_id}"%',)).fetchall()]
        plan = json.loads(row["plan_json"])
        return {"interface": INTERFACE, "decision_id": decision_id, "app": row["app"], "task_kind": row["task_kind"],
                "situation": json.loads(row["situation_json"]), "options": json.loads(row["options_json"]),
                "stakes": json.loads(row["stakes_json"]),
                "prediction": {m: {k: i.get(k) for k in ("p_success", "expected_utility", "family_context_trials", "analogy")}
                               for m, i in plan["methods"].items()},
                "chosen": row["chosen"], "best_estimate": plan["best"], "exploring": bool(row["exploring"]),
                "asked_at": row["asked_at"], "asked_in_session": row["session_uuid"], "status": row["status"],
                "outcome": row["outcome_json"] and json.loads(row["outcome_json"]),
                "feedback_source": row["feedback_source"], "told_by": row["told_by"], "told_at": row["told_at"],
                "learning": row["learning_json"] and json.loads(row["learning_json"]),
                "reports": json.loads(row["reports_json"]), "events": events,
                "selector_journal_record": self._journal_record(decision_id)}

    def _journal_record(self, decision_id):
        for e in self.selector.journal.events():
            if e.get("trial_id") == decision_id:
                return {"method": e["method"], "correct": e["correct"], "feedback_source": e.get("feedback_source"),
                        "shadow": e.get("shadow"), "predicted_p": e.get("predicted_p")}
        return None

    def agenda(self, app):
        conn = self.store._conn()
        waiting = [dict(r) for r in conn.execute(
            "SELECT decision_id, task_kind, chosen, asked_at FROM core_decisions WHERE app=? AND "
            "status='awaiting_outcome' ORDER BY asked_at DESC LIMIT 20", (app,)).fetchall()]
        from ..cognition.uncertainty_garden import UncertaintyGarden
        questions = [{"uncertainty_id": q["uncertainty_id"], "question": q["question"][:300],
                      "what_would_resolve_it": (q.get("what_would_resolve_it") or "")[:300]}
                     for q in UncertaintyGarden().open_uncertainties()][:10]
        patterns = [{"key": c.key, "belief": c.content, "level": c.notes.replace("evidence_level=", "")}
                    for c in self.sk.models.get_all_active() if c.key.startswith("self.patterns.")]
        counts = conn.execute("SELECT COUNT(*), SUM(status='outcome_recorded') FROM core_decisions").fetchone()
        return {"interface": INTERFACE, "app": app,
                "awaiting_outcomes": waiting,
                "open_questions": questions,
                "patterns_about_myself": patterns,
                "vigilant_for_change": self.sk.expects_change(),
                "relevant_description_features": sorted(f for f, v in self.selector.relevant_features().items()
                                                        if v["relevant"]) if self.selector.analogy else [],
                "decisions": {"total": counts[0] or 0, "with_outcome": counts[1] or 0},
                "apps": [a["app"] for a in self.apps()]}

    def health(self):
        return {"interface": INTERFACE, "version": VERSION, "core_db": str(self.core_db),
                "selector_db": str(self.selector_db), "selector_digest": self.selector.digest(),
                "session_uuid": self.session_uuid}


def inbox_handler(core, operation):
    """CommandInbox handler for core_ask / core_tell / core_know. The sender must be a registered app. The
    answer (or refusal) is written to ``<inbox>/replies/<request file stem>.json`` so file-based applications
    (the Bridge, EZ-FEA's transport) can read their decision id; the inbox itself is unchanged."""
    def handle(msg, _session):
        try:
            result = getattr(core, operation)(msg.sender, **msg.args)
        except InterfaceError as exc:
            result = {"interface": INTERFACE, "error": {"code": exc.code, "message": str(exc)}}
            _reply(msg, result)
            raise
        _reply(msg, result)
        return result
    return handle


def _reply(msg, result):
    if not getattr(msg, "path", None):
        return
    replies = Path(msg.path).parent / "replies"
    replies.mkdir(exist_ok=True)
    target = replies / f"{Path(msg.path).stem}.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, target)


def wilson_interval(s, n):
    return wilson(s, n)
