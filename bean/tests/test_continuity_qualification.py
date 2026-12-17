"""Qualification scenarios for the BEAN Lifelong Continuity P0 slice.

All people, places and values are synthetic. These tests prove behavior of the
software under simulation; they say nothing about outcomes for real people.
"""
from __future__ import annotations

import json
import socket
import sqlite3

import pytest

from bean.continuity import (AccessDenied, Assertion, ContinuityStore, RecallGate, Response,
                             VesselAuthError, consolidate, continuity_kpis, correct, deletion_ledger,
                             export_store, preflight, remember, restore, submit)
from bean.continuity import seal
from bean.continuity.portable import RestoreError

PASS = "synthetic-owner-passphrase"
FAST = {"n": 2 ** 10, "r": 8, "p": 1}


def A(subject, value, *, domain="personal", kind="preference", cls="user_reported", src="owner", **kw):
    return Assertion(subject=subject, value=value, domain=domain, kind=kind, source_class=cls,
                     source_id=src, **kw)


def login(store, vessel_id, secret):
    ch = store.issue_challenge(vessel_id)
    return store.authenticate(vessel_id, ch, ContinuityStore.answer_challenge(secret, vessel_id, ch))


@pytest.fixture
def env(tmp_path):
    store = ContinuityStore(tmp_path / "rowan.db", PASS, kdf=FAST)
    vid, secret = store.register_vessel("synthetic desktop", "desktop")
    session = login(store, vid, secret)
    yield store, session, vid, secret, tmp_path
    try:
        store.close()
    except Exception:
        pass


# ── seal primitives ──────────────────────────────────────────────────────

def test_seal_round_trip_and_tamper_detection():
    key = b"k" * 32
    env_ = seal.seal(key, b"synthetic memory", b"aad")
    assert seal.open_sealed(key, env_, b"aad") == b"synthetic memory"
    flipped = bytearray(env_)
    flipped[20] ^= 1
    for bad, aad, k in ((bytes(flipped), b"aad", key), (env_, b"other", key), (env_, b"aad", b"x" * 32)):
        with pytest.raises(seal.SealError):
            seal.open_sealed(k, bad, aad)


def test_database_file_holds_no_plaintext(env):
    store, s, *_ = env
    remember(store, s, A("preference.morning_drink", "cardamom tea with oat milk"))
    store.checkpoint()
    raw = store.path.read_bytes()
    assert b"cardamom" not in raw and b"morning_drink" not in raw


# ── longitudinal & cross-session recall ──────────────────────────────────

def test_longitudinal_recall_across_decades_and_sessions(env):
    store, s, vid, secret, tmp = env
    timeline = [("1998-06-01", "home.city", "Lakeview"), ("2011-03-15", "home.city", "Harbor Falls"),
                ("2024-09-30", "home.city", "Pine Hollow")]
    for date, subj, val in timeline:
        out = remember(store, s, A(subj, val, kind="experience", valid_from=date,
                                   supersedes_prior=True))
        assert out["outcome"] in ("new_memory", "superseded_prior")
    remember(store, s, A("skill.welding", "certified TIG welder since 2009", domain="professional", kind="skill"))
    store.close()

    reopened = ContinuityStore(tmp / "rowan.db", PASS)  # new process / new session
    s2 = login(reopened, vid, secret)
    p = preflight(reopened, "Which city is home now?", session=s2)
    assert [r["value"] for r in p.established] == ["Pine Hollow"]
    assert [r["value"] for r in p.history] == ["Lakeview", "Harbor Falls"]
    assert preflight(reopened, "help me plan a welding project", session=s2).established[0]["subject"] == "skill.welding"
    reopened.close()


def test_wrong_passphrase_cannot_open(env):
    store, *_, tmp = env
    store.close()
    with pytest.raises(PermissionError):
        ContinuityStore(tmp / "rowan.db", "not-the-passphrase")


# ── vessels ──────────────────────────────────────────────────────────────

def test_cross_device_identity_continuity(env):
    store, s, *_ = env
    phone, phone_secret = store.register_vessel("synthetic phone", "mobile")
    remember(store, s, A("routine.evening_walk", "walks the dog at 7pm", kind="routine"))
    ps = login(store, phone, phone_secret)
    rec = preflight(store, "evening walk routine", session=ps).established[0]
    assert rec["value"] == "walks the dog at 7pm"
    # Same memory, now seen from a second device, adds no corroboration by itself
    out = remember(store, ps, A("routine.evening_walk", "walks the dog at 7pm", kind="routine"))
    assert out["outcome"] == "repeat_no_new_evidence"


def test_unauthorized_and_revoked_vessels(env):
    store, s, vid, secret, _ = env
    with pytest.raises(VesselAuthError):
        store.issue_challenge("vsl_doesnotexist")
    ch = store.issue_challenge(vid)
    with pytest.raises(VesselAuthError):
        store.authenticate(vid, ch, "0" * 64)                       # wrong response
    ch = store.issue_challenge(vid)
    good = ContinuityStore.answer_challenge(secret, vid, ch)
    store.authenticate(vid, ch, good)
    with pytest.raises(VesselAuthError):
        store.authenticate(vid, ch, good)                           # replayed challenge
    forged = type(s)(vid, "f" * 32, s.expires_at)
    with pytest.raises(VesselAuthError):
        submit(store, forged, A("x.y", "z"))                        # forged session
    cid = submit(store, s, A("goal.marathon", "run a marathon by 40", kind="goal"))
    store.revoke_vessel(vid)
    with pytest.raises(VesselAuthError):
        submit(store, s, A("goal.other", "x", kind="goal"))
    assert consolidate(store, cid)["outcome"] == "vessel_revoked"   # queued work from it is refused
    assert store.audit_entries("vessel_auth_failed")


# ── evidence qualification ───────────────────────────────────────────────

def test_false_memory_injection_by_repetition_never_verifies(env):
    store, s, *_ = env
    for _ in range(50):
        remember(store, s, A("history.won_lottery", "won the state lottery in 2003", kind="experience",
                             cls="third_party_testimony", src="pushy acquaintance"))
    rec = store.records_for_subject("history.won_lottery")[0]
    assert rec["verification"] == "unverified"
    assert rec["confidence"] == pytest.approx(0.5)
    assert rec["independent_sources"] == 1 and rec["total_assertions"] == 50


def test_corroboration_is_not_verification(env):
    store, s, *_ = env
    remember(store, s, A("education.degree", "BS mechanical engineering", kind="knowledge"))
    out = remember(store, s, A("education.degree", "BS Mechanical  Engineering", kind="knowledge",
                               cls="third_party_testimony", src="former classmate"))
    assert out["outcome"] == "corroborated"
    rec = store.records_for_subject("education.degree")[0]
    assert rec["verification"] == "corroborated" and rec["confidence"] < 0.9
    out = remember(store, s, A("education.degree", "BS mechanical engineering", kind="knowledge",
                               cls="independently_verified", src="registrar", verifier_ref="synthetic-transcript-001"))
    assert out["outcome"] == "verified"
    with pytest.raises(ValueError):
        A("education.degree", "x", cls="independently_verified", src="nobody")  # no verifier_ref


def test_contradictory_evidence_is_preserved_not_overwritten(env):
    store, s, *_ = env
    remember(store, s, A("relationship.sister_birthday", "March 4", domain="personal", kind="relationship"))
    weak = remember(store, s, A("relationship.sister_birthday", "March 14", kind="relationship",
                                cls="inference", src="calendar guesser"))
    assert weak["outcome"] == "conflict_preserved" and weak["established_demoted"] == []
    p = preflight(store, "sister birthday", session=s)
    assert [r["value"] for r in p.established] == ["March 4"]
    assert [r["value"] for r in p.contested] == ["March 14"]
    peer = remember(store, s, A("relationship.sister_birthday", "March 5", kind="relationship",
                                cls="firsthand_observation", src="synthetic calendar sensor"))
    assert peer["established_demoted"]                              # equal-strength conflict
    p = preflight(store, "sister birthday", session=s)
    assert p.established == [] and len(p.contested) == 3


def test_memory_correction_persists(env):
    store, s, *_ = env
    wrong = remember(store, s, A("preference.coffee", "takes coffee black", cls="third_party_testimony",
                                 src="old roommate"))["record_id"]
    result = correct(store, wrong, "takes coffee with honey", reason="owner corrected")
    again = remember(store, s, A("preference.coffee", "Takes coffee BLACK", cls="third_party_testimony",
                                 src="someone else"))
    assert again["outcome"] == "previously_corrected"
    p = preflight(store, "how do they take coffee", session=s)
    assert [r["value"] for r in p.established] == ["takes coffee with honey"]
    assert store.read_record(result["replacement"])["correction_of"] == wrong


# ── consent, deletion, confidentiality ───────────────────────────────────

def test_consent_required_and_revocation(env):
    store, s, *_ = env
    med = A("health.medication_schedule", "synthetic med A at 08:00", domain="health", kind="health")
    assert remember(store, s, med)["outcome"] == "consent_required"
    store.set_consent("health", True)
    assert remember(store, s, med)["outcome"] == "new_memory"
    assert preflight(store, "medication schedule", session=s).established
    store.set_consent("health", False)                              # revoke: hidden immediately
    p = preflight(store, "medication schedule", session=s)
    assert p.established == [] and p.withheld_domains == ["health"]
    assert store.set_consent("health", False, purge=True) == 1      # purge: really deleted
    store.set_consent("health", True)
    assert preflight(store, "medication schedule", session=s).established == []


def test_data_deletion_is_unrecoverable(env):
    store, s, *_ = env
    rid = remember(store, s, A("experience.private_note", "synthetic secret orchid", kind="experience"))["record_id"]
    assert store.delete_record(rid)
    store.checkpoint()
    rec = store.read_record(rid)
    assert rec["status"] == "deleted" and rec["content_available"] is False
    assert store.conn.execute("SELECT COUNT(*) FROM record_keys WHERE record_id=?", (rid,)).fetchone()[0] == 0
    assert store.conn.execute("SELECT COUNT(*) FROM candidates WHERE payload_sealed IS NOT NULL").fetchone()[0] == 0
    assert preflight(store, "orchid secret", session=s).established == []
    assert b"orchid" not in store.path.read_bytes()
    assert store.verify_audit()["ok"]                               # history intact, content gone


def test_cross_domain_confidentiality_for_apps(env):
    store, s, *_ = env
    store.set_consent("finance", True)
    remember(store, s, A("finance.savings_goal", "save for a lathe", domain="finance", kind="goal"))
    remember(store, s, A("skill.lathe_work", "experienced manual lathe operator", domain="professional", kind="skill"))
    store.grant("axiom.ez_cad", "professional", "fabrication_assistance")
    p = preflight(store, "lathe project", principal="axiom.ez_cad", purpose="fabrication_assistance")
    assert {r["domain"] for r in p.established} == {"professional"}
    assert p.withheld_domains == []                                 # app learns nothing about finance
    with pytest.raises(AccessDenied):
        preflight(store, "lathe", principal="axiom.ez_cad", purpose=None)
    assert preflight(store, "lathe project", principal="axiom.ez_cad", purpose="marketing").established == []
    assert store.audit_entries("app_recall")


# ── backup, restore, model replacement, offline ──────────────────────────

def test_backup_restore_replays_later_deletions_and_detects_tamper(env):
    store, s, vid, secret, tmp = env
    keep = remember(store, s, A("value.honesty", "values plain honesty", kind="value"))["record_id"]
    gone = remember(store, s, A("experience.embarrassing", "synthetic embarrassing story", kind="experience"))["record_id"]
    export_store(store, tmp / "backup.json")
    store.delete_record(gone)                                       # deleted AFTER the backup
    ledger = deletion_ledger(store)

    restored = restore(tmp / "backup.json", tmp / "restored.db", PASS, replay_tombstones=ledger)
    assert restored.read_record(keep)["value"] == "values plain honesty"
    assert restored.read_record(gone)["content_available"] is False
    s2 = login(restored, vid, secret)                               # vessels survive restore
    assert preflight(restored, "honesty", session=s2).established
    restored.close()

    doc = json.loads((tmp / "backup.json").read_text())
    doc["tables"]["records"][0]["confidence"] = 0.99
    (tmp / "tampered.json").write_text(json.dumps(doc))
    with pytest.raises(RestoreError):
        restore(tmp / "tampered.json", tmp / "t.db", PASS)
    with pytest.raises(PermissionError):
        restore(tmp / "backup.json", tmp / "w.db", "wrong-passphrase")


def test_audit_chain_detects_tampering(env):
    store, s, *_ = env
    remember(store, s, A("goal.learn_piano", "learn piano", kind="goal"))
    assert store.verify_audit()["ok"]
    store.conn.execute("UPDATE audit SET actor='attacker' WHERE seq=2")
    store.conn.commit()
    assert store.verify_audit()["ok"] is False


def _respond_model_a(task, packet):
    return Response(text="; ".join(packet.summary_lines()))


def _respond_model_b(task, packet):
    known = packet.known_subjects()
    return Response(text=f"{len(known)} established items considered")


def test_model_replacement_keeps_identical_recall(env):
    store, s, *_ = env
    remember(store, s, A("decision.cnc_controller", "chose an open-source controller", kind="decision",
                         reasoning="avoid vendor lock-in", domain="professional"))
    gate = RecallGate(store)
    ra = gate.run("which cnc controller did we choose", _respond_model_a, session=s, responder_name="model_a")
    rb = gate.run("which cnc controller did we choose", _respond_model_b, session=s, responder_name="model_b")
    assert [r["record_id"] for r in ra.packet.established] == [r["record_id"] for r in rb.packet.established]
    assert ra.packet.decisions[0]["reasoning"] == "avoid vendor lock-in"


def test_offline_operation(env, monkeypatch):
    store, s, *_ = env
    def no_network(*a, **k):
        raise OSError("network disabled for offline qualification")
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    remember(store, s, A("routine.coffee_time", "coffee at 6am", kind="routine"))
    assert RecallGate(store).run("coffee routine", _respond_model_a, session=s).packet.established


# ── mandatory recall: rediscovery and redundant questions are penalized ──

def test_gate_flags_redundant_questions_rediscovery_and_contradictions(env):
    store, s, *_ = env
    remember(store, s, A("project.bean.storage", "SQLite with WAL", domain="development", kind="decision",
                         reasoning="local-first, boring on purpose"))
    remember(store, s, A("preference.units", "metric units", kind="preference"))

    def forgetful(task, packet):
        return Response(text="...",
                        questions=[{"subject": "preference.units", "text": "Metric or imperial?"}],
                        new_findings=[{"subject": "project.bean.storage", "value": "sqlite with wal"}],
                        assertions=[{"subject": "project.bean.storage", "value": "Postgres"}])

    def attentive(task, packet):
        return Response(text="Using SQLite/WAL and metric, as established.")

    gate = RecallGate(store)
    bad = gate.run("plan the bean storage work in metric units", forgetful, session=s)
    assert sorted(v["type"] for v in bad.violations) == [
        "contradicts_established_decision", "rediscovery", "redundant_question"]
    good = gate.run("plan the bean storage work in metric units", attentive, session=s)
    assert good.clean
    k = continuity_kpis(store)
    assert k["redundant_questions"] == 1 and k["rediscoveries"] == 1
    assert k["continuity_violation_rate"] == pytest.approx(3 / 2)


def test_missing_context_is_reported_not_invented(env):
    store, s, *_ = env
    p = preflight(store, "what is my blood type", session=s)
    assert p.established == [] and p.recall_confidence == 0.0
    assert "blood" in p.unmatched_terms


def test_folds_in_existing_core_world_claims(env, tmp_path):
    store, s, *_ = env
    core = sqlite3.connect(":memory:")
    core.row_factory = sqlite3.Row
    from bean.world.model_store import CLAIMS_SCHEMA as WORLD_SCHEMA  # existing Core table definition
    core.executescript(WORLD_SCHEMA)
    core.execute("INSERT INTO world_claims(claim_id,key,content,category,source_type,confidence,active,created_at) "
                 "VALUES ('c1','env.workshop_temperature','workshop is unheated in winter','environment','event_log',0.7,1,'2026-01-01')")
    p = preflight(store, "workshop temperature in winter", session=s, core_conn=core)
    assert p.core_claims and p.core_claims[0]["claim_id"] == "c1"


def test_human_override_owner_can_resolve_bean_conflict(env):
    store, s, *_ = env
    remember(store, s, A("decision.retire_year", "2045", kind="decision", reasoning="original plan"))
    c = remember(store, s, A("decision.retire_year", "2040", kind="decision", cls="firsthand_observation",
                             src="synthetic planner vessel"))
    assert c["outcome"] == "conflict_preserved"
    correct(store, store.records_for_subject("decision.retire_year")[0]["record_id"], "2045",
            reason="owner decides")
    p = preflight(store, "retire year decision", session=s)
    assert [r["value"] for r in p.established] == ["2045"] and p.contested == []
