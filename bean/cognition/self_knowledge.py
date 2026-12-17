"""Self-knowledge: what BEAN has learned, folded back into who BEAN is.

History (see docs/BEAN_SELF_KNOWLEDGE.md): June-July 2026 built the brain -
Memory Core ("nothing is deleted, everything is logged"), Self/World Model,
Autobiography, Uncertainty Garden, Brain 0.13 hypothesis discipline. October-
December built learning - SpongeTD, ExperienceCycle, transfer gates, neural
learning, method selection - each in its own SHA-chained journal. None of the
learning modules wrote to the event spine, and the self-model kept describing
BEAN from June tables. BEAN could learn, but it could not know that it had.

This module closes that gap without a new memory system:

* **Read** every learning journal read-only (SQLite ``mode=ro``), verifying each
  SHA chain with the same digest rule as ``bean.optimization.autodev.Journal``.
* **Translate** what they record into Brain 0.13's vocabulary: an evidence level
  (observed ... contradicted) and an action permission, computed from counts and
  intervals, never from wording.
* **Remember** the result as ``self.*`` world claims (``ModelStore``: superseded,
  never deleted, so the history of BEAN's beliefs about itself is kept), as
  Brain 0.13 hypotheses with evidence links (``SpeculativeEngine``), and as
  events on the canonical event spine - only when something actually changed.

Everything reported is derived from records with a source reference. Absence of
a source is reported as absence, not as incompetence. Host-attested outcomes in
those journals are not independently verified here.
"""
from __future__ import annotations

import hashlib
import json
import uuid
import math
import re
import sqlite3
from pathlib import Path

from ..memory.event_logger import EventType, Severity, Source, log_event
from ..world.claim import ClaimCategory, ClaimSource, make_claim
from ..world.model_store import ModelStore

SCHEMA = "bean.self_knowledge.v1"
LEVEL_CONFIDENCE = {"observed": 0.95, "strongly_supported": 0.9, "supported": 0.75, "weakly_supported": 0.5,
                    "speculative": 0.3, "hypothetical": 0.25, "unknown": 0.2, "contradicted": 0.1}

INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS self_knowledge_index (
    key TEXT PRIMARY KEY,
    hypothesis_id TEXT NOT NULL,
    evidence_level TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now','utc'))
);
CREATE TABLE IF NOT EXISTS self_knowledge_experiences (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now','utc')),
    UNIQUE(key, kind)
);
CREATE TABLE IF NOT EXISTS self_knowledge_investigations (
    uncertainty_id TEXT PRIMARY KEY,
    key TEXT NOT NULL,
    signature TEXT NOT NULL,
    conclusion TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now','utc'))
);
"""


# ----------------------------------------------------------------- reading
def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def read_journal(path):
    """Read an autodev Journal without writing to it; verify its SHA chain.

    Returns {"status": "absent"|"verified", "events": [...], "tip": str}.
    Raises ValueError on a broken chain (tampering is never silently ignored).
    """
    p = Path(path)
    if not p.exists():
        return {"status": "absent", "events": [], "tip": None, "path": str(p)}
    conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attempts'").fetchone()
        if not has:
            return {"status": "absent", "events": [], "tip": None, "path": str(p)}
        prior, events = "GENESIS", []
        for previous, payload, entry in conn.execute(
                "SELECT previous_digest, payload, entry_digest FROM attempts ORDER BY id"):
            body = json.loads(payload)
            expected = hashlib.sha256(_canonical({"previous": prior, "payload": body})).hexdigest()
            if expected != entry or previous != prior:
                raise ValueError(f"altered or discontinuous learning journal: {p.name}")
            events.append(body)
            prior = expected
        return {"status": "verified", "events": events, "tip": prior, "path": str(p)}
    finally:
        conn.close()


def _ro(path, sql, params=()):
    p = Path(path)
    if not p.exists():
        return None
    conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()


def wilson(successes, n, z=1.6449):
    """90% Wilson interval for a success proportion."""
    if n == 0:
        return 0.0, 1.0
    phat = successes / n
    denom = 1 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    half = z * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def evidence_level(successes, n):
    """Evidence for 'this works' from verified trials (pre-declared thresholds)."""
    lo, hi = wilson(successes, n)
    if n < 3:
        return "speculative"
    if hi < 0.5:
        return "contradicted"
    if lo >= 0.5 and n >= 30 and hi - lo <= 0.25:
        return "strongly_supported"
    if lo >= 0.5 and n >= 10:
        return "supported"
    return "weakly_supported"


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).casefold()).strip("_")[:48] or "unnamed"


# -------------------------------------------------------------- derivation
class Finding(dict):
    """One thing BEAN can say about itself, with its evidence."""


def selector_findings(path, change_min_side=4):
    j = read_journal(path)
    if j["status"] == "absent":
        return [], j
    trials = [e for e in j["events"] if e.get("objective") == "bean.method_selection.trial.v1"]
    by = {}
    contradictions = set()
    outcomes = []
    for e in trials:
        if e["method"] == "ask":
            outcomes += [{**e, "method": m, "correct": v, "predicted_p": None, "conflicts_filed": []}
                         for m, v in (e.get("shadow") or {}).items()]
        elif e.get("correct") is not None:
            outcomes.append(e)
    for e in outcomes:
        k = (e["method"], e["family"])
        row = by.setdefault(k, {"s": 0, "n": 0, "p": 0.0, "pn": 0, "seq": [], "src": {}, "srcctx": {}})
        row["n"] += 1
        row["s"] += 1 if e["correct"] else 0
        row["seq"].append(1 if e["correct"] else 0)
        src = row["src"].setdefault(e.get("feedback_source", "host"), [0, 0])
        src[0] += 1 if e["correct"] else 0
        src[1] += 1
        sc = row["srcctx"].setdefault(json.dumps(e["context"], sort_keys=True), {}).setdefault(
            e.get("feedback_source", "host"), [0, 0])
        sc[0] += 1 if e["correct"] else 0
        sc[1] += 1
        if e.get("predicted_p") is not None:
            row["p"] += e["predicted_p"]
            row["pn"] += 1
        for c in e.get("conflicts_filed", []):
            contradictions.add(tuple(c))
    out = []
    for (method, family), r in sorted(by.items()):
        lo, hi = wilson(r["s"], r["n"])
        level = "contradicted" if (method, family) in contradictions and hi < 0.75 else evidence_level(r["s"], r["n"])
        series = _series_stats(r["seq"], r["src"], r["srcctx"])
        probe = diagnose({"successes": r["s"], "trials": r["n"], **series}, change_min_side)
        # A belief is also contradicted when it stopped holding (worked, then failed) or when feedback
        # sources disagree about the same situation, even if the overall record still looks good.
        if probe["decisive"] and probe["option"] in (1, 2):
            level = "contradicted"
        rate = r["s"] / r["n"]
        predicted = r["p"] / r["pn"] if r["pn"] else None
        works = lo >= 0.5
        # Selection bias, stated: a learner uses a method mostly where it expects it to work.
        text = (f"Using {method} on {family} tasks succeeded in {r['s']} of {r['n']} verified trials "
                f"(90% interval {lo:.2f}-{hi:.2f}), measured only in the situations where I chose it or graded it in "
                f"shadow while asking.")
        if (method, family) in contradictions:
            text += f" I trusted it more than that (mean prediction {predicted:.2f}); trust was formally contested."
        out.append(Finding(key=f"self.competence.{_slug(method)}.{_slug(family)}",
                           kind="competence", text=text, level=level,
                           hypothesis=f"Using {method} on {family} tasks succeeds more often than not",
                           value={"method": method, "family": family, "successes": r["s"], "trials": r["n"],
                                  "rate": round(rate, 4), "interval_90": [round(lo, 4), round(hi, 4)],
                                  "mean_predicted": None if predicted is None else round(predicted, 4),
                                  "works": works, "measured_on": "situations where I chose this method",
                                  **series},
                           source=f"selector:{Path(path).name}@{j['tip'][:16]}"))
    # Calibration of BEAN's own pre-action predictions, judged prequentially against
    # a running base rate (what it would have said knowing only its overall record).
    sse, sse_base, n, seen_s, seen_n = 0.0, 0.0, 0, 0, 0
    for e in trials:
        if e["method"] == "ask" or e.get("correct") is None or e.get("predicted_p") is None:
            continue
        y = 1.0 if e["correct"] else 0.0
        base = (seen_s + 1) / (seen_n + 2)
        sse += (e["predicted_p"] - y) ** 2
        sse_base += (base - y) ** 2
        n += 1
        seen_s += int(y)
        seen_n += 1
    if n:
        brier, base_brier = sse / n, sse_base / n
        better = brier < base_brier
        out.append(Finding(key="self.calibration.method_selection", kind="calibration",
                           text=(f"Before acting I predicted my own success {n} times. My Brier score was "
                                 f"{brier:.3f} against {base_brier:.3f} for my running base rate: my "
                                 f"self-predictions were {'better' if better else 'not better'} than knowing "
                                 "only my overall record."),
                           level=("supported" if better and n >= 30 else "weakly_supported" if better
                                  else "contradicted" if n >= 30 else "speculative"),
                           hypothesis="My predictions of my own success beat my base rate",
                           value={"predictions": n, "brier": round(brier, 5), "base_rate_brier": round(base_brier, 5)},
                           source=f"selector:{Path(path).name}@{j['tip'][:16]}"))
    return out, j


def _series_stats(seq, by_source, by_source_ctx=None):
    shared = {c: v for c, v in (by_source_ctx or {}).items() if len(v) >= 2}
    return {"outcomes": "".join(map(str, seq[-200:])), "by_source": {k: list(v) for k, v in sorted(by_source.items())},
            "by_source_in_shared_contexts": {c: {k: list(x) for k, x in sorted(v.items())}
                                            for c, v in sorted(shared.items())}}


def _best_split(seq, min_side=4):
    """The split where the method looks most clearly good before and bad after (or None)."""
    best = None
    for k in range(min_side, len(seq) - min_side + 1):
        es, en, ls, ln = sum(seq[:k]), k, sum(seq[k:]), len(seq) - k
        gap = wilson(es, en)[0] - wilson(ls, ln)[1]
        if best is None or gap > best[0]:
            best = (gap, k, es, en, ls, ln)
    return best


DIAGNOSES = ("It does not work in this situation", "The situation changed after I learned it",
             "The feedback I received was wrong", "It was transient (noise or a passing change)")


def diagnose(value, change_min_side=4):
    """Which explanation does the evidence favour for a contradicted competence belief?

    Uses only the recorded verified outcomes. Returns the favoured option index (or None), whether the
    test is decisive, and every test run with its result, so the conclusion can be checked.
    """
    tests, lean, decisive = [], None, False
    s, n = value.get("successes", 0), value.get("trials", 0)
    seq = [int(c) for c in value.get("outcomes", "")]
    recent = seq[-10:]
    rs, rn = sum(recent), len(recent)
    sources = value.get("by_source", {})
    # Wrong feedback: in the SAME situation, one feedback source reports success where another reports
    # failure. Comparing across situations would blame a source for the tasks it happened to judge.
    shared = value.get("by_source_in_shared_contexts", {})
    if shared:
        good, bad = set(), set()
        for ctx_key, srcs in shared.items():
            g = [k for k, (a, b) in srcs.items() if b >= 5 and wilson(a, b)[0] >= 0.5]
            bd = [k for k, (a, b) in srcs.items() if b >= 5 and wilson(a, b)[1] < 0.5]
            if g and bd:
                good.update(g)
                bad.update(bd)
        good, bad = sorted(good - bad), sorted(bad - good)
        tests.append(f"feedback sources compared within the same situations: success reported by "
                     f"{good or 'none'}, failure by {bad or 'none'}")
        if good and bad:
            return {"option": 2, "decisive": True, "tests": tests, "bad_sources": bad, "good_sources": good,
                    "reason": (f"In the same situations, {bad} reported failure where {good} reported success.")}
    elif len(sources) >= 2:
        tests.append("several feedback sources, but never on the same situation, so they cannot be compared")
    else:
        tests.append("only one feedback source, so a wrong label cannot be separated from a real failure")
    # Recovery.
    if rn >= 8 and wilson(rs, rn)[0] >= 0.5:
        tests.append(f"last {rn} outcomes recovered ({rs}/{rn})")
        return {"option": 3, "decisive": True, "tests": tests,
                "reason": f"The most recent {rn} outcomes recovered ({rs}/{rn})."}
    # Change: good before some point, bad after it (best split; both sides need >= 4 outcomes).
    split = _best_split(seq, change_min_side)
    if split:
        gap, k, es, en, ls, ln = split
        elo, ehi = wilson(es, en)
        llo, lhi = wilson(ls, ln)
        tests.append(f"best split after outcome {k}: before {es}/{en} (90% {elo:.2f}-{ehi:.2f}), "
                     f"after {ls}/{ln} (90% {llo:.2f}-{lhi:.2f})")
        if elo >= 0.5 and lhi < 0.5:
            return {"option": 1, "decisive": True, "tests": tests, "split_at": k + (n - len(seq)),
                    "reason": (f"It worked for its first {en} outcomes ({es}/{en}) and then failed ({ls}/{ln}): "
                               "the situation changed.")}
        changed = elo > lhi
    else:
        tests.append(f"too few outcomes ({len(seq)}) to look for a change")
        changed = False
    # Steady failure.
    lo, hi = wilson(s, n)
    tests.append(f"overall {s}/{n} (90% {lo:.2f}-{hi:.2f})")
    if n >= 6 and hi < 0.5 and not changed:
        single = len(sources) < 2
        return {"option": 0, "decisive": True, "tests": tests,
                "reason": (f"It failed steadily ({s}/{n}) with no sign of an earlier period when it worked"
                           + (", assuming my single feedback source is right." if single else "."))}
    if hi < 0.75:
        lean = 0
    return {"option": lean, "decisive": False, "tests": tests,
            "reason": "Not enough evidence yet to separate the explanations."}


TRANSFER_LEVEL = {"accepted": "strongly_supported", "accepted_constant": "supported",
                  "rejected": "contradicted", "inconclusive": "hypothetical"}


def experience_findings(path):
    j = read_journal(path)
    if j["status"] == "absent":
        return [], j
    latest, episodes = {}, {}
    for e in j["events"]:
        if e.get("kind") == "transfer":
            d = e["data"]
            latest[(d["space"], d["target_family"])] = d
        elif e.get("kind") == "episode":
            d = e["data"]
            k = d.get("space", "?")
            row = episodes.setdefault(k, {"n": 0, "correct": 0})
            row["n"] += 1
            row["correct"] += 1 if (d.get("outcome") or {}).get("correct") else 0
    out = []
    for (space, family), d in sorted(latest.items()):
        meaning = {"accepted": "transfers there as a learned distinction (beat every control and constant)",
                   "accepted_constant": "is usable there but acts as a family-wide default, not a distinction",
                   "rejected": "does not transfer there",
                   "inconclusive": "has not been shown either way there"}[d["decision"]]
        out.append(Finding(key=f"self.lessons.{_slug(space)}.transfer.{_slug(family)}", kind="transfer",
                           text=f"My lesson '{space}' {meaning}: {d['reason']}.",
                           level=TRANSFER_LEVEL[d["decision"]],
                           hypothesis=f"My lesson '{space}' applies to {family}",
                           value={"space": space, "family": family, "decision": d["decision"],
                                  "selection_sha256": d.get("selection_sha256"), "audit_sha256": d.get("audit_sha256")},
                           source=f"experience:{Path(path).name}@{j['tip'][:16]}"))
    for space, r in sorted(episodes.items()):
        out.append(Finding(key=f"self.lessons.{_slug(space)}.experience", kind="experience",
                           text=f"I have {r['n']} recorded episodes in '{space}'; {r['correct']} were verified correct.",
                           level="observed", hypothesis=None,
                           value={"space": space, "episodes": r["n"], "correct": r["correct"]},
                           source=f"experience:{Path(path).name}@{j['tip'][:16]}"))
    return out, j


def neural_findings(path):
    j = read_journal(path)
    if j["status"] == "absent":
        return [], j
    out = []
    ck = [e for e in j["events"] if e.get("objective") == "bean.neural.recall.checkpoint.v2"]
    ver = [e for e in j["events"] if e.get("objective") == "bean.neural.verification.v2" and e.get("kind") == "recall"]
    decisions = _ro(path, "SELECT decision FROM neural_decisions_v2 WHERE kind='recall' ORDER BY id") or []
    if ck or decisions:
        digest = ck[-1]["weight_digest"] if ck else None
        verified = bool(digest and any(v["weight_digest"] == digest and v["passed"] for v in ver))
        names = [d[0] for d in decisions]
        level = "strongly_supported" if verified else "supported" if digest else "hypothetical"
        text = (("My learned recall is verified by an independent final evaluation." if verified else
                 "My learned recall passed my promotion gate (full-store, held-out) but has no independent "
                 "final verification yet." if digest else "I have no consolidated learned recall model."))
        text += f" Recall sleep decisions so far: {names.count('promoted')} promoted, " \
                f"{sum(n.startswith('rejected') for n in names)} rejected, " \
                f"{sum(n.startswith('insufficient') for n in names)} insufficient evidence."
        out.append(Finding(key="self.neural.recall", kind="neural", text=text, level=level,
                           hypothesis="My learned recall beats lexical recall",
                           value={"weight_digest": digest, "verified": verified, "decisions": names},
                           source=f"neural:{Path(path).name}@{j['tip'][:16]}"))
    return out, j


def policy_findings(path):
    """SpongeTD Q-learning (BEAN's oldest learner): scored checkpoints only; host-attested, so capped at supported."""
    j = read_journal(path)
    if j["status"] == "absent":
        return [], j
    cks = [e for e in j["events"] if e.get("objective") == "sponge.td.v1" and isinstance(e.get("quality"), dict)]
    if not cks:
        return [], j
    last = cks[-1]
    q = last["quality"]
    domains = {}
    try:
        from ..optimization.sponge_td import unpack
        for k in unpack(last["memory"]):
            st = json.loads(k)
            if isinstance(st, list) and len(st) == 3 and st[0] == "bean-learning-v1":
                domains[st[1]] = domains.get(st[1], 0) + 1
    except Exception:  # an unreadable memory blob is reported, not guessed at
        domains = None
    improved = sum(1 for e in cks if e["quality"].get("delta", 0) > 0)
    level = ("contradicted" if q.get("delta", 0) <= 0 else
             "supported" if q.get("promotable") else "weakly_supported")
    text = (f"My Q-learned policy has {len(cks)} scored checkpoint(s), {improved} beating their baseline. "
            f"The latest changed the host's score by {q.get('delta')} over {q.get('sample_count')} evaluation "
            f"episodes ({'promotable' if q.get('promotable') else 'not promotable'}); these scores are reported by "
            f"the host and not independently verified.")
    if domains:
        text += f" It holds learned values for {sum(domains.values())} states in {', '.join(sorted(domains))}."
    return [Finding(key="self.lessons.policy.q_learning", kind="lesson", text=text, level=level,
                    hypothesis="My Q-learned policy beats its baseline",
                    value={"checkpoints": len(cks), "improved": improved, "latest": q, "steps": last.get("steps"),
                           "domains": domains},
                    source=f"policy:{Path(path).name}@{j['tip'][:16]}")], j


def reasoning_findings(path, refute_after=2):
    """Native symbolic rules (procedural memory): taught-only, confirmed by experience, or refuted."""
    j = read_journal(path)
    if j["status"] == "absent":
        return [], j
    from ..learning.local_reasoner import LocalReasoner, _agreements, _refuted
    reader = LocalReasoner(bank=None, refute_after=refute_after)
    events = [{"kind": e.get("kind"), "data": e.get("data")} for e in j["events"] if e.get("kind")]
    rules = [e["data"] for e in events if e["kind"] == "local_rule"]
    out = []
    for r in rules:
        obs = reader.labeled_observations(r["domain"], r["grammar"], events)
        agree = _agreements(r["grammar"], r["operation"], obs)
        refuted = _refuted(r["grammar"], r["operation"], obs, refute_after)
        n, s_ = len(agree), sum(agree)
        level = "contradicted" if refuted else "hypothetical" if n == 0 else evidence_level(s_, n)
        state = ("refuted by sustained contradiction in host feedback" if refuted else
                 "taught but never tested by labelled experience" if n == 0 else
                 f"agreed with {s_} of {n} labelled outcomes")
        origin = r.get("origin", "teaching")
        out.append(Finding(key=f"self.skills.rule.{_slug(r['domain'])}.{_slug(r['grammar'])}.{r['rule_id'][:10]}",
                           kind="rule", text=(f"My native rule '{r['operation']}' for {r['domain']} ({r['grammar']}, "
                                              f"from {origin}) is {state}."),
                           level=level, hypothesis=f"Rule '{r['operation']}' answers {r['domain']} {r['grammar']} questions",
                           value={"domain": r["domain"], "grammar": r["grammar"], "operation": r["operation"],
                                  "rule_id": r["rule_id"], "labelled": n, "agreed": s_, "refuted": refuted,
                                  "origin": origin, "refute_after": refute_after},
                           source=f"reasoning:{Path(path).name}@{j['tip'][:16]}"))
    return out, j


def ledger_findings(path):
    p = Path(path)
    if not p.exists():
        return [], {"status": "absent", "path": str(p), "tip": None}
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    statuses = {}
    for r in rows:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    causal = [r["lesson_id"] for r in rows if r.get("causal_learning_demonstrated")]
    text = (f"My research ledger records {len(rows)} lessons ({', '.join(f'{k}: {v}' for k, v in sorted(statuses.items()))}). "
            + (f"{len(causal)} meet the ledger's causal-learning proof contract ({', '.join(causal)})."
               if causal else "None yet meets the ledger's causal-learning proof contract."))
    return [Finding(key="self.research.lessons", kind="ledger", text=text, level="observed", hypothesis=None,
                    value={"lessons": len(rows), "statuses": statuses, "causal": causal},
                    source=f"ledger:{p.name}@{digest[:16]}")], {"status": "verified", "path": str(p), "tip": digest}


READERS = {"selector": selector_findings, "experience": experience_findings,
           "neural": neural_findings, "policy": policy_findings, "reasoning": reasoning_findings, "ledger": ledger_findings}


# ------------------------------------------------------------------ engine
class SelfKnowledge:
    """Fold verified learning records into BEAN's self-model, hypotheses and event spine."""

    def __init__(self, sources: dict, *, model_store=None, speculation_conn=None, selector=None,
                 trust_model=None, self_correct=False, generalize=False, use_patterns=False,
                 pattern_window=6):
        unknown = set(sources) - set(READERS)
        if unknown:
            raise ValueError(f"unknown self-knowledge sources: {sorted(unknown)}")
        self.sources = {k: str(v) for k, v in sources.items() if v}
        # Acting on conclusions is opt-in: a writable selector (to set aside stale or untrusted evidence)
        # and the relationship trust model (to lower trust in a feedback source shown to be wrong).
        self.selector, self.trust_model, self.self_correct = selector, trust_model, bool(self_correct)
        # Generalise a source shown wrong in >= 2 families to all families; lift it per family when it proves
        # reliable there. Requires self_correct and a writable selector.
        self.generalize = bool(generalize)
        # Let established patterns about myself change how I check (Lab046).
        self.use_patterns = bool(use_patterns)
        # Vigilance follows the recent rate of change: of my last `pattern_window` experiences (concluded changes
        # and stable experiences), at least 2 must be changes. None = never fade (Lab047 behaviour).
        self.pattern_window = pattern_window
        self.models = model_store or ModelStore()
        from ..memory.store import get_store
        self._conn = speculation_conn or get_store()._conn()
        self._conn.executescript(INDEX_SCHEMA)
        self._conn.commit()

    def gather(self):
        findings, sources = [], {}
        for name, path in sorted(self.sources.items()):
            try:
                found, meta = (selector_findings(path, self._change_min_side()) if name == "selector"
                               else READERS[name](path))
            except ValueError as exc:  # broken chain: report, never use
                sources[name] = {"status": "rejected", "reason": str(exc), "path": path}
                continue
            sources[name] = {k: meta.get(k) for k in ("status", "tip", "path")}
            findings.extend(found)
        return findings, sources

    def _summary(self, findings, sources):
        levels = {}
        for f in findings:
            levels[f["level"]] = levels.get(f["level"], 0) + 1
        works = [f["value"]["method"] + "@" + f["value"]["family"] for f in findings
                 if f["kind"] == "competence" and f["level"] in ("supported", "strongly_supported")]
        fails = [f["value"]["method"] + "@" + f["value"]["family"] for f in findings
                 if f["kind"] == "competence" and f["level"] == "contradicted"]
        absent = sorted(k for k, v in sources.items() if v["status"] != "verified")
        text = (f"I hold {len(findings)} evidence-backed beliefs about my own learning "
                f"({', '.join(f'{k}: {v}' for k, v in sorted(levels.items())) or 'none'}). "
                f"Methods I can rely on: {', '.join(works) or 'none established'}. "
                f"Methods shown not to work where I tried them: {', '.join(fails) or 'none'}."
                + (f" Sources I could not read: {', '.join(absent)}." if absent else ""))
        return Finding(key="self.knowledge.summary", kind="summary", text=text, level="observed", hypothesis=None,
                       value={"levels": levels, "reliable": works, "unreliable": fails,
                              "sources": {k: v["status"] for k, v in sources.items()}},
                       source="self_knowledge:" + hashlib.sha256(_canonical(
                           sorted((k, v.get("tip")) for k, v in sources.items())).decode().encode()).hexdigest()[:16])

    def sync(self, session_uuid):
        """Bring self-claims, hypotheses and the event spine up to date. Idempotent."""
        findings, sources = self.gather()
        findings += self._pattern_findings()
        if self.use_patterns:
            self._note_stable(findings)
        lifted = self._lift_generalisations(findings) if (self.generalize and self.self_correct
                                                          and self.selector is not None) else []
        findings.append(self._summary(findings, sources))
        changed, events, actions = [], 0, []
        for f in findings:
            prior = self.models.get_active(f["key"])
            prior_value = prior.parsed_value() if prior else None
            if prior and prior.content == f["text"] and prior_value == f["value"]:
                continue
            claim = make_claim(f["key"], f["text"],
                               ClaimCategory.UNCERTAINTY if f["level"] in ("contradicted", "speculative", "hypothetical")
                               else ClaimCategory.SELF,
                               ClaimSource.INFERENCE if f["kind"] in ("competence", "calibration") else ClaimSource.EVENT_LOG,
                               LEVEL_CONFIDENCE[f["level"]], f["value"], source_ref=f["source"],
                               evidence=[f["source"]], notes=f"evidence_level={f['level']}")
            self.models.save(claim)
            hyp = self._mirror_hypothesis(session_uuid, f) if f.get("hypothesis") else None
            prior_level = (prior.notes or "").replace("evidence_level=", "") if prior else None
            etype = (EventType.FACT_LEARNED if prior is None else
                     EventType.CAPABILITY_CHANGE if f["kind"] == "competence" and prior_level != f["level"]
                     else EventType.SELF_MODEL_UPDATE)
            severity = Severity.WARN if f["level"] == "contradicted" and prior_level != "contradicted" else Severity.INFO
            log_event(session_uuid, etype, f["text"][:500], Source.SYSTEM, subtype="self_knowledge",
                      data={"schema": SCHEMA, "key": f["key"], "evidence_level": f["level"],
                            "previous_level": prior_level, "value": f["value"], "source_ref": f["source"],
                            "hypothesis_id": hyp, "claim_id": claim.claim_id}, severity=severity)
            events += 1
            question = self._tend_garden(f, prior_level)
            if question and f["kind"] == "competence":
                d = self.investigate(session_uuid, f, question)
                if d and d.get("actions"):
                    actions.extend(d["actions"])
            changed.append({"key": f["key"], "level": f["level"], "previous_level": prior_level,
                            "uncertainty_id": question})
        return {"schema": SCHEMA, "findings": len(findings), "changed": changed, "events_logged": events,
                "actions": actions + lifted,
                "sources": sources}

    _GARDEN_NS = uuid.UUID("6b1f6f0e-5f2b-4f37-9c55-0b8a2f1d7e11")
    _OPTIONS = DIAGNOSES

    def _tend_garden(self, f, prior_level):
        """A newly contradicted self-belief becomes an open question; recovery resolves it as transient."""
        from .uncertainty_garden import UncertaintyGarden, UncertaintyRecord
        if f.get("kind") not in ("competence", "lesson", "rule", "neural"):
            return None
        uid = str(uuid.uuid5(self._GARDEN_NS, f["key"]))
        garden = UncertaintyGarden()
        from ..memory.store import get_store
        row = get_store().fetchone("SELECT status FROM uncertainty_records WHERE uncertainty_id=?", (uid,))
        if f["level"] == "contradicted" and (row is None or row["status"] != "open"):
            if row is not None:   # re-opened after an earlier resolution
                get_store().execute("UPDATE uncertainty_records SET status='open' WHERE uncertainty_id=?", (uid,))
                get_store().commit()
                return uid
            garden.plant(UncertaintyRecord(
                question=f"Why was my belief contradicted? {f['text'][:300]}",
                what_would_resolve_it=("Further verified outcomes in the same situation: sustained failure means "
                                       "it does not work here; recovery means it was transient; a check of the "
                                       "feedback source separates wrong labels from a changed situation."),
                significance=0.8, uncertainty_id=uid), [(o, 0.25) for o in self._OPTIONS])
            return uid
        if row is not None and row["status"] == "open" and f["level"] in ("supported", "strongly_supported", "observed"):
            opts = {o["interpretation"]: o["option_id"] for o in garden.options(uid)}
            garden.resolve(uid, opts[self._OPTIONS[3]],
                           f"Evidence recovered to {f['level']} ({f['source']}).")
            return uid
        return uid if row is not None else None

    def investigate(self, session_uuid, f, uid):
        """Test the open question's explanations against recorded outcomes; resolve it when one test is decisive."""
        from ..memory.store import get_store
        from .uncertainty_garden import UncertaintyGarden
        row = get_store().fetchone("SELECT status FROM uncertainty_records WHERE uncertainty_id=?", (uid,))
        if row is None or row["status"] != "open":
            return None
        d = diagnose(f["value"], self._change_min_side())
        signature = hashlib.sha256(_canonical([d["option"], d["decisive"], d["tests"]])).hexdigest()
        prev = self._conn.execute("SELECT signature FROM self_knowledge_investigations WHERE uncertainty_id=?",
                                  (uid,)).fetchone()
        if prev and prev[0] == signature:
            return d
        garden = UncertaintyGarden()
        opts = {o["interpretation"]: o["option_id"] for o in garden.options(uid)}
        evidence = f"{'; '.join(d['tests'])} [{f['source']}]"
        conclusion = None
        if d["option"] is not None and d["decisive"]:
            conclusion = DIAGNOSES[d["option"]]
            garden.resolve(uid, opts[conclusion], d["reason"] + " Tests: " + "; ".join(d["tests"]))
        elif d["option"] is not None:
            garden.add_evidence(uid, opts[DIAGNOSES[d["option"]]], evidence, supports=True, weight_delta=0.1)
            garden.review(uid)
        else:
            garden.review(uid)
        self._conn.execute("INSERT OR REPLACE INTO self_knowledge_investigations(uncertainty_id, key, signature,"
                           " conclusion) VALUES (?,?,?,?)", (uid, f["key"], signature, conclusion))
        self._conn.commit()
        if conclusion and self.self_correct:
            d["actions"] = self._act(session_uuid, f, d, uid)
        if conclusion:
            self._remember_in_wisdom(session_uuid, f, d, uid, conclusion)
        log_event(session_uuid, EventType.REFLECTION,
                  (f"I investigated why '{f['key']}' was contradicted: " +
                   (f"concluded '{conclusion}'. {d['reason']}" if conclusion else d["reason"]))[:500],
                  Source.SYSTEM, subtype="self_investigation",
                  data={"schema": SCHEMA, "key": f["key"], "uncertainty_id": uid, "conclusion": conclusion,
                        "decisive": d["decisive"], "tests": d["tests"], "source_ref": f["source"],
                        "actions": d.get("actions", [])})
        return d

    def expects_change(self):
        """Am I currently vigilant for change? (>= 3 concluded changes and, unless fading is off, changes are recent)"""
        if not self.use_patterns:
            return False
        if self.pattern_window is None:
            from ..wisdom import list_loop_signatures
            return any(l["name"] == "self:situation_changed" and int(l["recurrence_count"]) >= 3
                       for l in list_loop_signatures(limit=50))
        rows = self._conn.execute("SELECT kind FROM self_knowledge_experiences ORDER BY seq").fetchall()
        kinds = [r[0] for r in rows]
        recent = kinds[-int(self.pattern_window):]
        return kinds.count("changed") >= 3 and recent.count("changed") >= 2

    def _note_experience(self, key, kind):
        cur = self._conn.execute("INSERT OR IGNORE INTO self_knowledge_experiences(key, kind) VALUES (?,?)", (key, kind))
        self._conn.commit()
        return cur.rowcount == 1

    def _note_stable(self, findings):
        """A method that has kept working in a family, with no change found, is a stable experience (once)."""
        noted = []
        for f in findings:
            if f["kind"] != "competence":
                continue
            v = f["value"]
            if v.get("trials", 0) < 30 or wilson(v.get("successes", 0), v["trials"])[0] < 0.5:
                continue
            concluded = self._conn.execute("SELECT 1 FROM self_knowledge_investigations WHERE key=? AND "
                                           "conclusion IS NOT NULL", (f["key"],)).fetchone()
            if concluded or diagnose(v, self._change_min_side())["option"] == 1:
                continue
            if self._note_experience(f["key"], "stable"):
                from ..wisdom import update_loop_signature
                update_loop_signature("self:stable", {"kind": "stable"}, role_a_pattern=v.get("method", ""),
                                      role_b_pattern=v.get("family", ""))
                noted.append(f["key"])
        return noted

    def _change_min_side(self):
        return 3 if self.expects_change() else 4

    def _lift_generalisations(self, findings):
        """Where an everywhere-distrusted source agrees with another source in the same situations, trust it there."""
        wild = {r["source"] for r in self.selector.revisions if r["kind"] == "distrust_source" and r["family"] == "*"}
        if not wild:
            return []
        lifted = []
        for f in findings:
            if f["kind"] != "competence":
                continue
            fam = f["value"].get("family")
            for ctx_key, srcs in f["value"].get("by_source_in_shared_contexts", {}).items():
                for src in wild:
                    if src not in srcs:
                        continue
                    others = [k for k in srcs if k != src]
                    a, b = srcs[src]
                    ok_src = b >= 5 and wilson(a, b)[0] >= 0.5
                    ok_other = any(srcs[o][1] >= 5 and wilson(*srcs[o])[0] >= 0.5 for o in others)
                    if ok_src and ok_other:
                        r = self.selector.revise(kind="trust_source", family=fam, source=src,
                                                 reason=f"In {fam}, {src} agreed with {others} in the same situations "
                                                        f"({ctx_key}).", evidence_ref=f["source"])
                        if r["recorded"]:
                            lifted.append({"action": "trust_source", "source": src, "family": fam})
        return lifted

    def _remember_in_wisdom(self, session_uuid, f, d, uid, conclusion):
        """Brain 0.9 wisdom: a conclusion is a recurring pattern; an action taken on it is a repair attempt."""
        from ..wisdom import record_repair_attempt, update_loop_signature
        kind = {0: "method_fails_here", 1: "situation_changed", 2: "feedback_wrong", 3: "transient"}[d["option"]]
        if kind == "situation_changed":
            self._note_experience(f["key"], "changed")
        actions = d.get("actions", [])
        update_loop_signature(f"self:{kind}", {"kind": kind, "conclusion": conclusion},
                              role_a_pattern=f["value"].get("method", ""), role_b_pattern=f["value"].get("family", ""),
                              repair_pattern=",".join(sorted({a["action"] for a in actions})) or "none")
        if actions:
            record_repair_attempt(session_uuid, "evidence_update",
                                  f"Acted on '{conclusion}' for {f['key']}: "
                                  + "; ".join(a["action"] for a in actions),
                                  pressure_before={}, evidence_refs=[f"uncertainty:{uid}", f["source"]])

    def _pattern_findings(self):
        """Conclusions I keep reaching become a belief about my own situation (counted, never inferred)."""
        from ..wisdom import list_loop_signatures
        text_for = {"method_fails_here": "a method I relied on turned out not to work in that kind of task",
                    "situation_changed": "a method stopped working after a change in the situation",
                    "feedback_wrong": "a feedback source turned out to be wrong",
                    "transient": "a contradiction turned out to be transient",
                    "stable": "a method kept working in a kind of task with no change"}
        out = []
        for loop in list_loop_signatures(limit=50):
            if not loop["name"].startswith("self:"):
                continue
            kind, n = loop["name"][5:], int(loop["recurrence_count"])
            level = "supported" if n >= 3 else "weakly_supported" if n == 2 else "speculative"
            out.append(Finding(key=f"self.patterns.{kind}", kind="pattern",
                               text=f"I have concluded {n} time(s) that {text_for.get(kind, kind)}.",
                               level=level, hypothesis=None, value={"kind": kind, "recurrences": n},
                               source=f"wisdom:{loop['loop_id']}"))
        return out

    def _act(self, session_uuid, f, d, uid):
        """Change what counts as evidence, as the conclusion says. Every change is a journal entry."""
        actions = []
        method, family = f["value"]["method"], f["value"]["family"]
        ref = f"uncertainty:{uid}"
        if d["option"] == 1 and self.selector is not None:
            r = self.selector.revise(kind="forget_before", family=family, method=method,
                                     before_index=d["split_at"], reason=d["reason"], evidence_ref=ref)
            actions.append({"action": "forget_before", "method": method, "family": family,
                            "before_index": d["split_at"], "recorded": r["recorded"]})
        if d["option"] == 2:
            for src in d["bad_sources"]:
                if self.selector is not None:
                    r = self.selector.revise(kind="distrust_source", family=family, source=src,
                                             reason=d["reason"], evidence_ref=ref)
                    actions.append({"action": "distrust_source", "source": src, "family": family,
                                    "recorded": r["recorded"]})
                if self.generalize and self.selector is not None:
                    fams = {x["family"] for x in self.selector.revisions
                            if x["kind"] == "distrust_source" and x["source"] == src and x["family"] != "*"}
                    if len(fams) >= 2:
                        g = self.selector.revise(kind="distrust_source", family="*", source=src,
                                                 reason=f"{src} was shown wrong in {len(fams)} task families: "
                                                        f"{', '.join(sorted(fams))}", evidence_ref=ref)
                        if g["recorded"]:
                            actions.append({"action": "distrust_source_everywhere", "source": src,
                                            "families": sorted(fams)})
                if self.trust_model is not None:
                    t = self.trust_model.apply_evidence(
                        src, "contradiction_created",
                        f"Feedback from {src} on {family} disagreed with {', '.join(d['good_sources'])}: {d['reason']}",
                        session_uuid=session_uuid)
                    actions.append({"action": "lower_trust", "source": src, "old": t["old_score"],
                                    "new": t["new_score"]})
        return actions

    def _mirror_hypothesis(self, session_uuid, f):
        """Keep a Brain 0.13 hypothesis in step with the evidence for this self-claim."""
        from ..speculation.speculative_engine import SpeculativeEngine
        engine = SpeculativeEngine(self._conn)
        row = self._conn.execute("SELECT hypothesis_id, evidence_level FROM self_knowledge_index WHERE key=?",
                                 (f["key"],)).fetchone()
        if row is None:
            hid = engine.create_hypothesis(session_uuid, f["hypothesis"], claim_type="hypothesis",
                                           evidence_level="hypothetical", confidence=0.3,
                                           source="self_knowledge")["hypothesis_id"]
            previous = None
        else:
            hid, previous = row[0], row[1]
        if previous != f["level"]:
            ref = [{"source_type": "learning_journal", "source_id": f["source"], "note": f["text"][:200]}]
            engine.promote_or_demote_hypothesis(
                hid, evidence_level=f["level"], confidence=LEVEL_CONFIDENCE[f["level"]],
                supporting=ref if f["level"] != "contradicted" else (),
                contradicting=ref if f["level"] == "contradicted" else (), reviewer="self_knowledge")
            self._conn.execute("INSERT OR REPLACE INTO self_knowledge_index(key, hypothesis_id, evidence_level)"
                               " VALUES (?,?,?)", (f["key"], hid, f["level"]))
            self._conn.commit()
        return hid

    # ------------------------------------------------------------ asking
    def query(self, topic=""):
        """What do I know about ``topic``? Grouped by how well it is supported."""
        words = [w for w in re.findall(r"[a-z0-9]+", topic.casefold()) if len(w) > 2]
        groups = {"established": [], "supported": [], "uncertain": [], "contradicted": []}
        for claim in self.models.get_all_active():
            if not claim.key.startswith(("self.competence", "self.lessons", "self.neural", "self.calibration",
                                         "self.research", "self.knowledge", "self.skills")):
                continue
            hay = (claim.key + " " + claim.content).casefold()
            if words and not all(w in hay for w in words):
                continue
            level = (claim.notes or "").replace("evidence_level=", "")
            bucket = ("contradicted" if level == "contradicted" else
                      "established" if level in ("observed", "strongly_supported") else
                      "supported" if level == "supported" else "uncertain")
            groups[bucket].append({"key": claim.key, "belief": claim.content, "evidence_level": level,
                                   "source_ref": claim.source_ref})
        found = sum(len(v) for v in groups.values())
        return {"schema": SCHEMA, "topic": topic, "beliefs": groups,
                "answer": (f"I have {found} recorded belief(s) about this." if found else
                           "I have no recorded evidence about this. I do not know.")}

    def history(self, key):
        """Every version of one self-belief, oldest first (claims are superseded, never deleted)."""
        from ..memory.store import get_store
        rows = get_store().fetchall("SELECT content, confidence, notes, source_ref, created_at, active FROM world_claims"
                                    " WHERE key=? ORDER BY id", (key,))
        return [dict(r) for r in rows]


def register_self_knowledge_handlers(inbox, engine, session_uuid_fn):
    inbox.register("self_knowledge_sync", lambda msg, _: engine.sync(session_uuid_fn()))
    inbox.register("self_knowledge_query", lambda msg, _: engine.query(**msg.args))
    inbox.register("self_knowledge_history", lambda msg, _: engine.history(**msg.args))
    return inbox
