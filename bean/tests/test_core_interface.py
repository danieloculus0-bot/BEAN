"""BEAN Core Interface v1: one persistent Core for every authorized application."""
import importlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from bean.interface import INTERFACE, BeanCore, InterfaceError
from bean.interface.client import BeanClient, BeanClientError
from bean.interface.server import serve

ROOT = Path(__file__).resolve().parents[2]
OPTIONS = {"quick": 1.0, "careful": 6.0, "ask": None}


@pytest.fixture
def core(tmp_path):
    c = BeanCore(tmp_path / "core")
    for app in ("ez-fea", "ez-cad", "claude"):
        c.register_app(app)
    yield c
    c.close()


def _decide(core, app, kind="bar", situation=None, ok=True, **kw):
    d = core.ask(app, task_kind=kind, situation=situation or {"taper": "none"}, options=OPTIONS, explore=False, **kw)
    m = d["choice"]["method"]
    if m == "ask":
        t = core.tell(app, decision_id=d["decision_id"], shadow={"quick": ok, "careful": True}, source="checker")
    else:
        t = core.tell(app, decision_id=d["decision_id"], success=ok if m == "quick" else True, source="checker")
    return d, t


def test_unregistered_application_is_refused(core):
    with pytest.raises(InterfaceError) as e:
        core.ask("stranger", task_kind="bar", situation={}, options=OPTIONS)
    assert e.value.code == "unauthorized_app"


def test_decision_id_links_situation_prediction_choice_outcome_source_and_learning(core):
    d, t = _decide(core, "ez-fea")
    assert d["interface"] == INTERFACE and d["decision_id"].startswith("dec_")
    tr = core.know("ez-fea", decision_id=d["decision_id"])
    assert tr["situation"] == {"taper": "none"} and tr["chosen"] == d["choice"]["method"]
    assert set(tr["prediction"]) == set(OPTIONS)
    assert tr["status"] == "outcome_recorded" and tr["feedback_source"] == "checker"
    assert tr["learning"]["selector_digest_before"] != tr["learning"]["selector_digest_after"]
    assert tr["selector_journal_record"]["feedback_source"] == "checker"
    assert {e["subtype"] for e in tr["events"]} == {"core.ask", "core.tell"}
    again = core.tell("ez-fea", decision_id=d["decision_id"], success=None if d["choice"]["method"] == "ask" else True,
                      shadow={"quick": True, "careful": True} if d["choice"]["method"] == "ask" else None,
                      source="second_checker")
    assert again["recorded"] is False and again["additional_report"] is True
    assert len(core.trace(d["decision_id"])["reports"]) == 2


def test_all_applications_share_one_learner(core):
    before = core.ask("ez-cad", task_kind="bar", situation={"taper": "none"}, options=OPTIONS, explore=False)
    for _ in range(12):
        _decide(core, "ez-fea", ok=True)              # EZ-FEA's experience...
    after = core.ask("ez-cad", task_kind="bar", situation={"taper": "none"}, options=OPTIONS, explore=False)
    quick = lambda d: next(x for x in [d["choice"], *d["alternatives"]] if x["method"] == "quick")  # noqa: E731
    assert quick(after)["p_success"] > quick(before)["p_success"]    # ...is EZ-CAD's knowledge
    assert after["choice"]["method"] == "quick"


def test_continuity_across_restart(core, tmp_path):
    ids = [_decide(core, "ez-fea", ok=True)[0]["decision_id"] for _ in range(6)]
    pending = core.ask("claude", task_kind="bar", situation={"taper": "none"}, options=OPTIONS, explore=False)
    digest = core.selector.digest()
    core.close()
    again = BeanCore(tmp_path / "core")
    try:
        assert again.selector.digest() == digest
        assert again.trace(ids[0])["status"] == "outcome_recorded"
        assert again.session_uuid != again.trace(ids[0])["asked_in_session"]
        agenda = again.know("claude")
        assert pending["decision_id"] in [w["decision_id"] for w in agenda["awaiting_outcomes"]]
        t = again.tell("claude", decision_id=pending["decision_id"],
                       success=True if pending["choice"]["method"] != "ask" else None,
                       shadow={"quick": True, "careful": True} if pending["choice"]["method"] == "ask" else None)
        assert t["recorded"] is True                  # an outcome told after a restart still closes the loop
    finally:
        again.close()


def test_two_processes_share_the_core_safely(core, tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    env.pop("BEAN_CORE_URL", None)
    body = json.dumps({"task_kind": "bar", "situation": {"taper": "none"}, "options": {"quick": 1.0}})
    out = subprocess.run([sys.executable, "-m", "bean.interface", "--home", str(tmp_path / "core"), "ask",
                          "--app", "ez-cad", "--json", "-"], input=body, capture_output=True, text=True, env=env,
                         cwd=ROOT, timeout=120)
    d = json.loads(out.stdout)
    subprocess.run([sys.executable, "-m", "bean.interface", "--home", str(tmp_path / "core"), "tell", "--app",
                    "ez-cad", "--json", "-"], input=json.dumps({"decision_id": d["decision_id"], "success": True}),
                   capture_output=True, text=True, env=env, cwd=ROOT, timeout=120, check=True)
    before = core.selector.digest()
    _decide(core, "ez-fea", ok=True)              # this process reloads the other process's learning first
    assert core.trace(d["decision_id"])["selector_journal_record"]["correct"] is True
    assert core.selector.digest() != before
    trials = [e for e in core.selector.journal.events() if e.get("trial_id") == d["decision_id"]]
    assert len(trials) == 1

def test_bean_asks_for_what_it_needs(core):
    for _ in range(3):
        _decide(core, "ez-fea", situation={"taper": "none", "load": "axial"})
    d = core.ask("ez-fea", task_kind="bar", situation={"taper": "none"}, options=OPTIONS, explore=False)
    assert {"kind": "missing_situation", "fields": ["load"]}.items() <= next(
        n for n in d["needs"] if n["kind"] == "missing_situation").items()
    fresh = core.ask("ez-fea", task_kind="new_kind", situation={}, options=OPTIONS, explore=False,
                     stakes={"success": 1.0, "failure": -100.0})
    assert fresh["choice"]["method"] == "ask"
    assert any(n["kind"] == "answer_and_grades" for n in fresh["needs"])


def test_contradiction_leads_bean_to_request_an_independent_check(core):
    for i in range(14):
        d = core.ask("ez-fea", task_kind="drifty", situation={"s": 1}, options={"quick": 1.0}, explore=False)
        core.tell("ez-fea", decision_id=d["decision_id"], success=i < 6)
    d = core.ask("ez-fea", task_kind="drifty", situation={"s": 1}, options={"quick": 1.0}, explore=False)
    assert any(n["kind"] == "independent_check" for n in d["needs"]) or d["investigations"] \
        or any("no longer describe" in r for r in d["reasons"])


def test_http_transport(tmp_path):
    home = tmp_path / "httphome"
    c = BeanCore(home)
    token = c.register_app("axiom")
    c.close()
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    proc = subprocess.Popen([sys.executable, "-m", "bean.interface", "--home", str(home), "serve", "--port", "0"],
                            stdout=subprocess.PIPE, text=True, env=env, cwd=ROOT)
    try:
        url = json.loads(proc.stdout.readline())["serving"]
        bean = BeanClient(url, token)
        assert bean.health()["interface"] == INTERFACE
        d = bean.ask(task_kind="bar", situation={"taper": "none"}, options=OPTIONS, app="spoofed")
        t = bean.tell(decision_id=d["decision_id"], success=True if d["choice"]["method"] != "ask" else None,
                      shadow={"quick": True, "careful": True} if d["choice"]["method"] == "ask" else None)
        assert t["recorded"]
        tr = bean.trace(d["decision_id"])
        assert tr["app"] == "axiom" and tr["told_by"] == "axiom"      # the token decides who is calling
        assert "awaiting_outcomes" in bean.know()
        with pytest.raises(BeanClientError) as e:
            BeanClient(url, "wrong").ask(task_kind="bar", situation={}, options=OPTIONS)
        assert e.value.status == 401
        with pytest.raises(BeanClientError) as e:
            bean.tell(decision_id="dec_000000000000000000000000", success=True)
        assert e.value.code == "unknown_decision"
    finally:
        proc.terminate()
        proc.wait(timeout=30)

def test_cli_transport(tmp_path):
    home = tmp_path / "clihome"
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    env.pop("BEAN_CORE_URL", None)
    run = lambda *a, inp=None: subprocess.run([sys.executable, "-m", "bean.interface", "--home", str(home), *a],  # noqa: E731
                                              input=inp, capture_output=True, text=True, env=env, cwd=ROOT,
                                              timeout=120)
    reg = run("register-app", "ez-cam")
    assert reg.returncode == 0 and json.loads(reg.stdout)["token"]
    ask = run("ask", "--app", "ez-cam", "--json", "-",
              inp=json.dumps({"task_kind": "toolpath", "situation": {"material": "al"}, "options": {"rough": 1.0}}))
    d = json.loads(ask.stdout)
    tell = run("tell", "--app", "ez-cam", "--json", "-", inp=json.dumps({"decision_id": d["decision_id"], "success": True}))
    assert json.loads(tell.stdout)["recorded"] is True
    tr = json.loads(run("trace", "--app", "ez-cam", d["decision_id"]).stdout)
    assert tr["outcome"]["success"] is True
    bad = run("ask", "--app", "nobody", "--json", "-", inp=json.dumps({"task_kind": "x", "situation": {}, "options": {"a": 1}}))
    assert bad.returncode == 2 and "unauthorized_app" in bad.stderr


def test_mcp_tools(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    home = tmp_path / "mcphome"
    c = BeanCore(home)
    c.register_app("claude")
    c.close()
    monkeypatch.setenv("BEAN_CORE_INTERFACE_ENABLED", "1")
    monkeypatch.setenv("BEAN_CORE_HOME", str(home))
    monkeypatch.setenv("BEAN_MCP_APP_ID", "claude")
    monkeypatch.delenv("BEAN_CORE_URL", raising=False)
    sys.modules.pop("integrations.chatgpt.server", None)
    server = importlib.import_module("integrations.chatgpt.server")
    d = server.bean_ask(task_kind="review", situation={"kind": "drawing"}, options={"checklist": 1.0})
    t = server.bean_tell(decision_id=d["decision_id"], success=True, source="engineer")
    assert t["recorded"] and server.bean_know(decision_id=d["decision_id"])["told_by"] == "claude"
    sys.modules.pop("integrations.chatgpt.server", None)


def test_command_inbox_transport_writes_replies(core, tmp_path):
    from bean.interface.core import inbox_handler
    from bean.runtime.inbox import CommandInbox
    inbox = CommandInbox(tmp_path / "inbox")
    for op in ("ask", "tell", "know"):
        inbox.register(f"core_{op}", inbox_handler(core, op))
    p = inbox.drop("core_ask", {"task_kind": "bar", "situation": {"taper": "none"}, "options": {"quick": 1.0}},
                   sender="ez-fea")
    bad = inbox.drop("core_ask", {"task_kind": "bar", "situation": {}, "options": {"quick": 1.0}}, sender="intruder")
    inbox.poll(core.session_uuid)
    reply = json.loads((tmp_path / "inbox" / "replies" / f"{p.stem}.json").read_text())
    assert reply["decision_id"].startswith("dec_")
    refused = json.loads((tmp_path / "inbox" / "replies" / f"{bad.stem}.json").read_text())
    assert refused["error"]["code"] == "unauthorized_app"
    t = inbox.drop("core_tell", {"decision_id": reply["decision_id"], "success": True}, sender="ez-fea")
    inbox.poll(core.session_uuid)
    assert json.loads((tmp_path / "inbox" / "replies" / f"{t.stem}.json").read_text())["recorded"] is True
