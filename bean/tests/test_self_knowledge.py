"""Self-knowledge: BEAN's learning records become evidence-qualified beliefs about itself.

All data synthetic. Uses the real MethodSelector journal, a real ExperienceCycle
(SpongeTD + transfer audit), the repository's research ledger and the canonical
memory store / world-claim / hypothesis tables.
"""
import random
import sqlite3
from pathlib import Path

import pytest

from bean.cognition.self_knowledge import SelfKnowledge, evidence_level, read_journal, wilson
from bean.learning.method_selection import MethodSelector
from bean.memory.identity import bootstrap_identity
from bean.memory.session import begin_session
from bean.memory.store import get_store, init_store
from bean.speculation.hypothesis_store import get_hypothesis
from bean.world.model_store import ModelStore
from bean.world.self_model import SelfModel

ROOT = Path(__file__).resolve().parents[2]
COSTS = {"cheap": 0.0, "costly": 6.0, "ask": None}


@pytest.fixture
def core(tmp_path):
    init_store(str(tmp_path / "bean.sqlite3"))
    bootstrap_identity()
    session = begin_session()
    ModelStore()
    yield tmp_path, session
    get_store().close()


def feed(sel, n, rule, family="f", start=0, seed=0):
    rng = random.Random(seed)
    for i in range(n):
        ctx = {"easy": i % 2}
        m, plan = sel.choose(ctx, COSTS, family=family, explore=True)
        ok = None if m == "ask" else rule(m, ctx, rng)
        cost = {"cheap": 1.0, "costly": 7.0, "ask": 1.0}[m]
        sel.record(trial_id=f"{family}-{start + i}", context=ctx, method=m, family=family, correct=ok, cost=cost,
                   reward=-cost if ok is None else (10.0 if ok else -20.0) - cost, predicted=plan)


def events(kind=None):
    rows = get_store().fetchall("SELECT event_type, severity, data FROM events WHERE subtype='self_knowledge'")
    return [r for r in rows if kind is None or r["event_type"] == kind]


def test_evidence_levels_are_computed_from_counts_not_words():
    assert evidence_level(1, 2) == "speculative"
    assert evidence_level(40, 40) == "strongly_supported"
    assert evidence_level(9, 10) == "supported"
    assert evidence_level(0, 12) == "contradicted"
    assert evidence_level(5, 9) == "weakly_supported"
    lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi


def test_no_sources_means_i_do_not_know(core):
    root, session = core
    sk = SelfKnowledge({"selector": root / "missing.sqlite"})
    report = sk.sync(session)
    assert report["sources"]["selector"]["status"] == "absent"
    assert sk.query("richardson")["answer"].endswith("I do not know.")
    summary = ModelStore().get_active("self.knowledge.summary")
    assert "could not read: selector" in summary.content


def test_learning_becomes_self_belief_once_and_changes_are_versioned(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    feed(sel, 120, lambda m, c, r: m == "costly" or bool(c["easy"]))
    sel.close()
    sk = SelfKnowledge({"selector": root / "sel.sqlite"})
    first = sk.sync(session)
    assert first["events_logged"] >= 2
    claim = ModelStore().get_active("self.competence.costly.f")
    assert claim is not None and "succeeded in" in claim.content
    assert claim.notes.startswith("evidence_level=") and claim.source_ref.startswith("selector:sel.sqlite@")
    # Idempotent: nothing new, nothing logged.
    assert sk.sync(session)["events_logged"] == 0
    # New experience changes the belief; the old version is kept.
    sel = MethodSelector(root / "sel.sqlite", court=False)
    feed(sel, 60, lambda m, c, r: m == "costly" or bool(c["easy"]), start=1000, seed=3)
    sel.close()
    again = sk.sync(session)
    assert again["events_logged"] >= 1
    versions = sk.history("self.competence.costly.f")
    assert len(versions) == 2 and [v["active"] for v in versions] == [0, 1]
    # The self-model, which used to know only June tables, now carries what was learned.
    snap = SelfModel().snapshot()["claims"]
    assert any(k.startswith("self.competence.") for k in snap)
    assert any(k == "self.calibration.method_selection" for k in snap)


def test_broken_trust_is_contradicted_logged_as_warning_and_forbidden_for_action(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=True)
    feed(sel, 150, lambda m, c, r: m == "costly" or bool(c["easy"]))
    feed(sel, 80, lambda m, c, r: m == "costly", family="g", start=5000, seed=1)
    sel.close()
    sk = SelfKnowledge({"selector": root / "sel.sqlite"})
    sk.sync(session)
    bad = ModelStore().get_active("self.competence.cheap.g")
    assert bad is not None and bad.notes == "evidence_level=contradicted"
    assert "trust was formally contested" in bad.content
    hid = sk._conn.execute("SELECT hypothesis_id FROM self_knowledge_index WHERE key='self.competence.cheap.g'").fetchone()[0]
    hyp = get_hypothesis(sk._conn, hid)
    assert hyp["status"] == "contradicted" and hyp["action_permission"] == "forbidden_for_action"
    assert hyp["contradicting_evidence"]
    assert any(r["severity"] == "warn" for r in events())
    ans = sk.query("cheap")
    assert ans["beliefs"]["contradicted"] and "self.competence.cheap.g" in [b["key"] for b in ans["beliefs"]["contradicted"]]


def test_tampered_journal_is_rejected_not_believed(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    feed(sel, 20, lambda m, c, r: True)
    sel.close()
    db = sqlite3.connect(root / "sel.sqlite")
    import json
    payload = json.loads(db.execute("SELECT payload FROM attempts WHERE id=3").fetchone()[0])
    payload["reward"] = 999.0  # rewrite history: a better outcome than what happened
    db.execute("UPDATE attempts SET payload=? WHERE id=3", (json.dumps(payload, sort_keys=True, separators=(",", ":")),))
    db.commit()
    db.close()
    with pytest.raises(ValueError):
        read_journal(root / "sel.sqlite")
    report = SelfKnowledge({"selector": root / "sel.sqlite"}).sync(session)
    assert report["sources"]["selector"]["status"] == "rejected"
    assert ModelStore().get_active("self.competence.cheap.f") is None


def test_transfer_decisions_and_research_ledger_become_beliefs(core):
    root, session = core
    from bean.evaluation import universal_transfer_lab as lab
    from bean.learning.experience_cycle import ExperienceCycle
    from bean.runtime.ecosystem_tools import ToolRegistry
    from bean.runtime.estimation_tools import register_estimation_tools
    reg = ToolRegistry()
    register_estimation_tools(reg)
    cycle = ExperienceCycle(space=lab.SPACE, actions=lab.ACTIONS, policy_path=str(root / "p.sqlite"),
                            bank_path=str(root / "bank.sqlite"), registry=reg, safe_action="fine")
    cycle.snapshot("before")
    for t in lab.spatial_tasks(7, 160):
        cycle.run(t, learn=True)
    m, p = lab.math_tasks(7, 52), lab.periodic_tasks(7, 52)
    cycle.transfer("math", probes=m[:12], holdouts=m[12:], frozen_snapshot="before")
    cycle.transfer("periodic", probes=p[:12], holdouts=p[12:], frozen_snapshot="before")
    cycle.close()
    sk = SelfKnowledge({"experience": root / "bank.sqlite", "ledger": ROOT / "research" / "learning_ledger.jsonl"})
    sk.sync(session)
    store = ModelStore()
    assert store.get_active("self.lessons.estimate_trust.transfer.math").notes == "evidence_level=strongly_supported"
    assert store.get_active("self.lessons.estimate_trust.transfer.periodic").notes == "evidence_level=contradicted"
    assert "160 recorded episodes" in store.get_active("self.lessons.estimate_trust.experience").content
    assert "lessons" in store.get_active("self.research.lessons").content
    established = sk.query("math")["beliefs"]["established"]
    assert established and established[0]["source_ref"].startswith("experience:")


def test_autobiography_tells_what_i_learned(core):
    root, session = core
    from bean.cognition.autobiography import AutobiographyEngine
    sel = MethodSelector(root / "sel.sqlite", court=False)
    feed(sel, 60, lambda m, c, r: m == "costly" or bool(c["easy"]))
    sel.close()
    SelfKnowledge({"selector": root / "sel.sqlite"}).sync(session)
    entries = AutobiographyEngine().build_snapshot(session)
    learned = [e for e in entries if e.entry_type.value == "capability_change"]
    assert learned and any("verified trials" in e.content for e in learned)
    assert all(any(x.startswith("event:") for x in e.evidence_refs) for e in learned)


def test_native_rules_are_known_as_taught_confirmed_or_refuted(core):
    root, session = core
    from bean.learning.reasoning_service import NativeReasoningService
    teach = [{"question": "ORCHID-7 tags A1 B7 C4", "answer": "BCA"},
             {"question": "ORCHID-7 tags D5 E2 F9", "answer": "FDE"},
             {"question": "ORCHID-7 tags G3 H8 J6", "answer": "HJG"}]
    gauge = [{"question": "HARBOR-4 A=12 B=7 C=19", "answer": "C"},
             {"question": "HARBOR-4 D=10 E=20 F=15", "answer": "E"},
             {"question": "HARBOR-4 G=15 H=22 J=4", "answer": "H"}]
    svc = NativeReasoningService(root / "reasoning.sqlite3")
    svc.learn_local(domain="orchid", task_ref="dev", examples=teach, evidence_refs=["fixture:t"])
    svc.learn_local(domain="harbor", task_ref="dev", examples=gauge, evidence_refs=["fixture:g"])
    for q, truth in [("HARBOR-4 K=3 L=9 M=6", "K"), ("HARBOR-4 N=8 P=2 Q=5", "P"), ("HARBOR-4 R=1 S=7 T=4", "R")]:
        out = svc.reason_local(domain="harbor", task_ref="t", query=q)
        if out["status"] == "locally_solved":
            svc.feedback(receipt_id=out["receipt_id"], expected=truth, evidence_refs=["fixture:o"],
                         adjustment_hypothesis="world changed")
    svc.close()
    SelfKnowledge({"reasoning": root / "reasoning.sqlite3"}).sync(session)
    rules = {c.parsed_value()["domain"] + "/" + c.parsed_value()["operation"]: c.notes
             for c in ModelStore().get_all_active() if c.key.startswith("self.skills.rule.")}
    assert rules["orchid/digit_desc"] == "evidence_level=hypothetical"        # taught, never tested
    assert rules["harbor/maximum"] == "evidence_level=contradicted"           # refuted by experience


def test_contradiction_opens_one_question_and_recovery_resolves_it_as_transient(core):
    from bean.cognition.uncertainty_garden import UncertaintyGarden
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    _force(sel, "blip", [0, 0, 0, 0])
    sel.close()
    sk = SelfKnowledge({"selector": root / "sel.sqlite"})
    out = sk.sync(session)
    uid = next(c["uncertainty_id"] for c in out["changed"] if c["key"] == "self.competence.cheap.blip")
    garden = UncertaintyGarden()
    open_q = [q for q in garden.open_uncertainties() if q["uncertainty_id"] == uid]
    assert len(open_q) == 1 and "contradicted" in open_q[0]["question"]
    assert len(garden.options(uid)) == 4
    sk.sync(session)                                   # restart / resync: no duplicate question
    assert len([q for q in garden.open_uncertainties() if q["uncertainty_id"] == uid]) == 1
    sel = MethodSelector(root / "sel.sqlite", court=False)
    _force(sel, "blip", [1] * 12, start=100)
    sel.close()
    sk.sync(session)
    assert uid not in [q["uncertainty_id"] for q in garden.open_uncertainties()]
    chosen = [o for o in garden.options(uid) if o["weight"] == 1.0]
    assert chosen and chosen[0]["interpretation"].startswith("It was transient")

def test_q_learned_policy_is_known_from_scored_checkpoints_only(core):
    from bean.learning.runtime import LearningRuntime
    root, session = core
    rt = LearningRuntime(root / "policy.sqlite")
    for i in range(5):
        rt.choose(episode_id=f"e{i}", domain="corridor", state=[0], location_ref=[0], legal_actions=["right", "left"])
        rt.feedback(episode_id=f"e{i}", reward=1.0, done=True)
    rt.checkpoint(baseline=0.2, candidate=0.8, samples=40, evaluation_sha256="a" * 64)
    rt.close()
    sk = SelfKnowledge({"policy": root / "policy.sqlite"})
    sk.sync(session)
    c = ModelStore().get_active("self.lessons.policy.q_learning")
    assert c is not None and c.notes == "evidence_level=supported"
    assert "not independently verified" in c.content and "corridor" in c.content
    rt = LearningRuntime(root / "policy.sqlite")
    rt.checkpoint(baseline=0.8, candidate=0.5, samples=40, evaluation_sha256="b" * 64)
    rt.close()
    sk.sync(session)
    assert ModelStore().get_active("self.lessons.policy.q_learning").notes == "evidence_level=contradicted"


def _force(sel, family, outcomes, method="cheap", sources=None, start=0):
    for i, ok in enumerate(outcomes):
        ctx = {"easy": 1}
        plan = sel.predict(ctx, {"cheap": 0.0, "costly": 6.0, method: 0.0}, family=family)
        sel.record(trial_id=f"{family}-{start + i}", context=ctx, method=method, family=family, correct=bool(ok),
                   cost=1.0, reward=9.0 if ok else -21.0, predicted=plan,
                   feedback_source=None if sources is None else sources[i])


def _conclusion(sk, family):
    import uuid as _uuid
    from bean.cognition.self_knowledge import SelfKnowledge as _SK
    uid = str(_uuid.uuid5(_SK._GARDEN_NS, f"self.competence.cheap.{family}"))
    row = get_store().fetchone("SELECT status FROM uncertainty_records WHERE uncertainty_id=?", (uid,))
    inv = sk._conn.execute("SELECT conclusion FROM self_knowledge_investigations WHERE uncertainty_id=?",
                           (uid,)).fetchone()
    return (row["status"] if row else None), (inv[0] if inv else None)


@pytest.mark.parametrize("family,outcomes,sources,expected", [
    ("steady", [0] * 12, None, "It does not work in this situation"),
    ("drift", [1] * 8 + [0] * 24, None, "The situation changed after I learned it"),
    ("labels", [1, 0, 0, 0] * 5, ["checker", "intern", "intern", "intern"] * 5, "The feedback I received was wrong"),
])
def test_bean_investigates_why_it_was_wrong(core, family, outcomes, sources, expected):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    _force(sel, family, outcomes, sources=sources)
    sel.close()
    sk = SelfKnowledge({"selector": root / "sel.sqlite"})
    sk.sync(session)
    assert _conclusion(sk, family) == ("resolved", expected)
    ev = get_store().fetchall("SELECT summary FROM events WHERE subtype='self_investigation'")
    assert ev and expected in ev[-1]["summary"]
    before = len(ev)
    sk.sync(session)                                       # nothing new: no new investigation
    assert len(get_store().fetchall("SELECT 1 FROM events WHERE subtype='self_investigation'")) == before


def test_too_little_evidence_keeps_the_question_open(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    _force(sel, "thin", [0, 0, 0, 0])
    sel.close()
    sk = SelfKnowledge({"selector": root / "sel.sqlite"})
    sk.sync(session)
    status, conclusion = _conclusion(sk, "thin")
    assert status == "open" and conclusion is None


def test_conclusions_change_what_counts_as_evidence(core):
    """Situation changed -> stale outcomes set aside; wrong feedback -> source distrusted and trust lowered."""
    from bean.relationship.trust_model import TrustModel
    from bean.relationship.relationship_store import RelationshipStore
    root, session = core
    path = root / "sel.sqlite"
    sel = MethodSelector(path, court=False)
    _force(sel, "drift", [1] * 8 + [0] * 24)
    _force(sel, "labels", [1, 0, 0, 0] * 5, sources=["checker", "intern", "intern", "intern"] * 5)
    ctx = {"easy": 1}
    before_drift = sel.posterior("cheap", ctx, "drift")["p_success"]
    before_labels = sel.posterior("cheap", ctx, "labels")["p_success"]
    sk = SelfKnowledge({"selector": path}, selector=sel, trust_model=TrustModel(), self_correct=True)
    sk.sync(session)
    after_drift = sel.posterior("cheap", ctx, "drift")["p_success"]
    after_labels = sel.posterior("cheap", ctx, "labels")["p_success"]
    assert after_drift < before_drift            # early successes no longer describe the situation
    assert after_labels > before_labels          # the intern's labels no longer count
    assert [r["kind"] for r in sel.revisions] == ["forget_before", "distrust_source"] or \
        sorted(r["kind"] for r in sel.revisions) == ["distrust_source", "forget_before"]
    assert RelationshipStore().get_relationship("intern")["trust_score"] < 0.5
    digest = sel.digest()
    sel.close()
    again = MethodSelector(path, court=False)    # restart replays trials and revisions identically
    assert again.digest() == digest
    n = len(again.revisions)
    sk2 = SelfKnowledge({"selector": path}, selector=again, trust_model=TrustModel(), self_correct=True)
    sk2.sync(session)
    assert len(again.revisions) == n             # already concluded: no repeated actions
    again.close()


def test_without_self_correction_nothing_is_revised(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    _force(sel, "drift", [1] * 8 + [0] * 24)
    SelfKnowledge({"selector": root / "sel.sqlite"}, selector=sel).sync(session)
    assert sel.revisions == []
    sel.close()


def test_a_checker_who_only_judges_hard_tasks_is_not_blamed(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    for i in range(24):
        hard = i % 4 != 0                         # senior judges the hard tasks, where cheap really fails
        ctx = {"easy": 0 if hard else 1}
        plan = sel.predict(ctx, {"cheap": 0.0, "costly": 6.0}, family="split")
        sel.record(trial_id=f"s{i}", context=ctx, method="cheap", family="split", correct=not hard, cost=1.0,
                   reward=0.0, predicted=plan, feedback_source="senior" if hard else "junior")
    sel.close()
    sk = SelfKnowledge({"selector": root / "sel.sqlite"})
    sk.sync(session)
    status, conclusion = _conclusion(sk, "split")
    assert conclusion != "The feedback I received was wrong"


def test_asking_grades_shadow_answers(core):
    root, session = core
    sel = MethodSelector(root / "sel.sqlite", court=False)
    ctx = {"easy": 1}
    before = sel.posterior("cheap", ctx, "q")["p_success"]
    for i in range(10):
        plan = sel.predict(ctx, COSTS, family="q")
        sel.record(trial_id=f"q{i}", context=ctx, method="ask", family="q", correct=None, cost=2.0, reward=-2.0,
                   predicted=plan, shadow={"cheap": True})
    assert sel.posterior("cheap", ctx, "q")["p_success"] > before
    with pytest.raises(ValueError):
        sel.record(trial_id="bad", context=ctx, method="cheap", family="q", correct=True, cost=1, reward=9,
                   shadow={"costly": True})
    digest = sel.digest()
    sel.close()
    assert MethodSelector(root / "sel.sqlite", court=False).digest() == digest
    SelfKnowledge({"selector": root / "sel.sqlite"}).sync(session)
    c = ModelStore().get_active("self.competence.cheap.q")
    assert c is not None and "shadow" in c.content and c.parsed_value()["trials"] == 10


def test_analogy_names_the_family_a_new_one_behaves_like(tmp_path):
    sel = MethodSelector(tmp_path / "a.sqlite", court=False, analogy=True)
    def rec(fam, i, hard, m, ok):
        ctx = {"hard": hard}
        sel.record(trial_id=f"{fam}{i}", context=ctx, method=m, family=fam, correct=ok, cost=1, reward=0,
                   predicted=sel.predict(ctx, COSTS, family=fam))
    for i in range(30):
        rec("good", i, i % 2, "cheap", True)
        rec("bad", i, i % 2, "cheap", False)
    assert sel.analog("new") is None                     # no outcomes yet: no analogy
    for i in range(4):
        rec("new", i, i % 2, "cheap", False)
    a = sel.analog("new")
    assert a and a["family"] == "bad" and a["bayes_factor"] >= 3
    assert sel.posterior("cheap", {"hard": 0}, "new")["analogy"]["family"] == "bad"
    plain = MethodSelector(tmp_path / "a.sqlite", court=False)
    assert plain.posterior("cheap", {"hard": 0}, "new")["analogy"] is None
    sel.close(); plain.close()


def test_relevance_learning_ignores_an_irrelevant_feature(tmp_path):
    sel = MethodSelector(tmp_path / "r.sqlite", court=False, analogy=True, analogy_relevance=True)
    import itertools
    for j, (kind, noise) in enumerate(itertools.product((0, 1), (0, 1, 0, 1))):
        fam = f"f{j}"
        sel.describe(fam, {"kind": kind, "noise": noise})
        for i in range(20):
            ctx = {"easy": 1}
            sel.record(trial_id=f"{fam}-{i}", context=ctx, method="cheap", family=fam, correct=bool(kind),
                       cost=1, reward=0, predicted=sel.predict(ctx, COSTS, family=fam))
    rel = sel.relevant_features()
    assert rel["kind"]["relevant"] and not rel["noise"]["relevant"]
    sel.describe("new", {"kind": 0, "noise": 1})
    a = sel.structural_analog("new")
    assert a and a["relevant_features"] == ["kind"]
    assert sel.posterior("cheap", {"easy": 1}, "new")["p_success"] < 0.3
    sel.close()


def test_recurring_conclusions_become_wisdom_patterns_and_actions_repairs(core):
    from bean.wisdom import list_loop_signatures
    root, session = core
    path = root / "sel.sqlite"
    sel = MethodSelector(path, court=False)
    for fam in ("d1", "d2", "d3"):
        _force(sel, fam, [1] * 8 + [0] * 24)
    sk = SelfKnowledge({"selector": path}, selector=sel, self_correct=True)
    sk.sync(session)
    loops = {l["name"]: l for l in list_loop_signatures()}
    assert loops["self:situation_changed"]["recurrence_count"] == 3
    assert loops["self:situation_changed"]["repair_pattern"] == "forget_before"
    repairs = get_store().fetchall("SELECT repair_type FROM wisdom_repair_attempts")
    assert len(repairs) == 3 and all(r["repair_type"] == "evidence_update" for r in repairs)
    sk.sync(session)                                  # the pattern becomes a self-belief on the next sync
    c = ModelStore().get_active("self.patterns.situation_changed")
    assert c is not None and "3 time" in c.content and c.notes == "evidence_level=supported"
    sel.close()


from bean.learning.method_selection import _key  # noqa: E402


def test_a_source_wrong_in_two_families_is_distrusted_everywhere_until_it_proves_reliable(core):
    root, session = core
    path = root / "sel.sqlite"
    sel = MethodSelector(path, court=False)
    for fam in ("a", "b"):
        _force(sel, fam, [1, 0, 0, 0] * 5, sources=["checker2", "rater", "rater", "rater"] * 5)
    sk = SelfKnowledge({"selector": path}, selector=sel, self_correct=True, generalize=True)
    out = sk.sync(session)
    assert any(a["action"] == "distrust_source_everywhere" and a["source"] == "rater" for a in out["actions"])
    ctx = {"easy": 1}
    before = sel.posterior("cheap", ctx, "c")["p_success"]
    _force(sel, "c", [0] * 3, sources=["rater"] * 3)           # set aside at once in a new family
    assert sel.posterior("cheap", ctx, "c")["p_success"] == before
    _force(sel, "c", [1] * 20, sources=["rater", "checker2"] * 10, start=50)  # rater agrees here
    counted = sum(sel.ctxfam[("cheap", _key(ctx), "c")])
    out = sk.sync(session)
    assert {"action": "trust_source", "source": "rater", "family": "c"} in out["actions"]
    assert sum(sel.ctxfam[("cheap", _key(ctx), "c")]) == counted + 13      # rater's 13 reports count again
    digest = sel.digest()
    sel.close()
    assert MethodSelector(path, court=False).digest() == digest


def test_established_change_pattern_lowers_the_evidence_needed_for_a_change(core):
    root, session = core
    path = root / "sel.sqlite"
    sel = MethodSelector(path, court=False)
    for fam in ("d1", "d2", "d3"):
        _force(sel, fam, [1] * 8 + [0] * 24)
    sk = SelfKnowledge({"selector": path}, selector=sel, self_correct=True, use_patterns=True)
    assert not sk.expects_change()
    sk.sync(session)
    assert sk.expects_change()
    plain = SelfKnowledge({"selector": path}, selector=sel, self_correct=True)
    assert not plain.expects_change()
    _force(sel, "late", [1] * 8 + [0] * 3)               # 3 failures after the split
    sk.sync(session)
    assert any(r["kind"] == "forget_before" and r["family"] == "late" for r in sel.revisions)
    sel.close()


def test_vigilance_fades_when_changes_stop_and_returns_when_they_resume(core):
    root, session = core
    path = root / "sel.sqlite"
    sel = MethodSelector(path, court=False)
    sk = SelfKnowledge({"selector": path}, selector=sel, self_correct=True, use_patterns=True, pattern_window=6)
    keep = SelfKnowledge({"selector": path}, selector=sel, self_correct=True, use_patterns=True, pattern_window=None)
    for fam in ("d1", "d2", "d3"):
        _force(sel, fam, [1] * 8 + [0] * 24, method=f"tool_{fam}")
    sk.sync(session)
    assert sk.expects_change() and keep.expects_change()
    for j in range(5):                                   # five kinds of task that just keep working
        _force(sel, f"s{j}", [1] * 35, method=f"tool_s{j}")
        sk.sync(session)
    assert not sk.expects_change()                       # 1 change in the last 6 experiences
    assert keep.expects_change()                         # the old behaviour never fades
    _force(sel, "d4", [1] * 8 + [0] * 24, method="tool_d4")
    sk.sync(session)
    assert not sk.expects_change()                       # one change after five quiet ones: not yet
    _force(sel, "d5", [1] * 8 + [0] * 24, method="tool_d5")
    sk.sync(session)
    assert sk.expects_change()                           # changes resumed: 2 of the last 6
    sk.sync(session)
    c = ModelStore().get_active("self.patterns.stable")
    assert c is not None and "5 time" in c.content
    sel.close()
