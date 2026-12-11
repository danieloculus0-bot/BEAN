"""Offline contract tests for the opt-in local LM Studio transport and provider."""
from __future__ import annotations

import io
import json
from urllib.error import HTTPError

import pytest

from bean.reasoning.lmstudio_provider import LMStudioProvider
from bean.reasoning.prompt_builder import OLLAMA_RESPONSE_SCHEMA
from bean.reasoning.reasoning_engine import adapter_from_name
from bean.voice.lmstudio import LMStudioClient, LMStudioError
from bean.voice.ollama import OllamaError

REPLY = json.dumps({
    "summary": "Validate the next change against held-out tests.",
    "observations": ["A local experiment was requested."],
    "interpretations": [], "assumptions": [],
    "uncertainties": ["Success has not been verified."],
    "evidence_refs": [], "candidate_steps": ["Run tests in an isolated workspace."],
    "risk_flags": [], "confidence": 0.55,
})

MODELS = {"data": [{"id": "qwen/qwen3.8-27b"}, {"id": "google/gemma-4-26b-a4b-qat"},
                   {"id": "text-embedding-nomic-embed-text-v1.5"}]}
STATE = {"data": [
    {"id": "qwen/qwen3.8-27b", "type": "vlm", "state": "not-loaded"},
    {"id": "google/gemma-4-26b-a4b-qat", "type": "vlm", "state": "loaded"},
    {"id": "text-embedding-nomic-embed-text-v1.5", "type": "embeddings", "state": "loaded"},
]}


class FakeResponse:
    def __init__(self, body):
        self.body = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read(self, *_):
        return self.body


class FakeServer:
    """Answers like LM Studio; records every request."""

    def __init__(self, routes=None, status=None):
        self.routes = {"/v1/models": MODELS, "/api/v0/models": STATE,
                       "/v1/chat/completions": {"model": "x", "choices": [
                           {"message": {"content": "Hi, BEAN here."}}]}}
        self.routes.update(routes or {})
        self.status = status
        self.requests = []

    def __call__(self, request, timeout=None):
        route = request.full_url.split("1234", 1)[1]
        body = json.loads(request.data) if request.data else None
        self.requests.append((route, dict(request.header_items()), body))
        if self.status:
            raise HTTPError(request.full_url, self.status, "err", {}, io.BytesIO(b""))
        if route not in self.routes:
            raise HTTPError(request.full_url, 404, "missing", {}, io.BytesIO(b""))
        return FakeResponse(self.routes[route])


def client(server, key=None):
    return LMStudioClient("http://127.0.0.1:1234", api_key=key, opener=server)


def test_refuses_remote_endpoints():
    with pytest.raises(ValueError, match="local LM Studio"):
        LMStudioClient("https://example.com:1234")


def test_lists_chat_models_without_embeddings():
    assert client(FakeServer()).models() == ["qwen/qwen3.8-27b", "google/gemma-4-26b-a4b-qat"]


def test_defaults_to_the_loaded_model():
    assert client(FakeServer()).select_model() == "google/gemma-4-26b-a4b-qat"


def test_explicit_model_must_be_downloaded():
    c = client(FakeServer())
    assert c.select_model("qwen/qwen3.8-27b") == "qwen/qwen3.8-27b"
    with pytest.raises(LMStudioError, match="isn't downloaded"):
        c.select_model("missing/model")


def test_nothing_loaded_does_not_pick_a_large_model_by_surprise():
    state = {"data": [dict(m, state="not-loaded") for m in STATE["data"]]}
    with pytest.raises(LMStudioError, match="No model is loaded"):
        client(FakeServer({"/api/v0/models": state})).select_model()


def test_falls_back_to_newer_api_listing():
    server = FakeServer({"/api/v1/models": {"models": [
        {"key": "qwen/qwen3.8-27b", "loaded_instances": [{"id": "qwen/qwen3.8-27b"}]}]}})
    del server.routes["/api/v0/models"]
    assert client(server).select_model() == "qwen/qwen3.8-27b"


def test_chat_sends_api_key_and_returns_reply():
    server = FakeServer()
    reply = client(server, key="secret").chat("m", [{"role": "user", "content": "hi"}])
    assert reply == "Hi, BEAN here."
    route, headers, body = server.requests[-1]
    assert route == "/v1/chat/completions"
    assert headers.get("Authorization") == "Bearer secret"
    assert body["stream"] is False and body["model"] == "m"


def test_no_key_means_no_authorization_header(monkeypatch, tmp_path):
    monkeypatch.delenv("BEAN_LMSTUDIO_API_KEY", raising=False)
    monkeypatch.setattr("bean.voice.lmstudio.KEY_FILE", tmp_path / "absent.txt")
    server = FakeServer()
    client(server).chat("m", [{"role": "user", "content": "hi"}])
    assert "Authorization" not in server.requests[-1][1]


def test_key_file_is_read(monkeypatch, tmp_path):
    monkeypatch.delenv("BEAN_LMSTUDIO_API_KEY", raising=False)
    key = tmp_path / "lmstudio_key.txt"
    key.write_text("from-file\n", encoding="utf-8")
    monkeypatch.setattr("bean.voice.lmstudio.KEY_FILE", key)
    assert LMStudioClient().api_key == "from-file"


def test_thinking_is_stripped_from_reply():
    server = FakeServer({"/v1/chat/completions": {"choices": [{"message": {
        "content": "<think>planning...</think>Final answer."}}]}})
    assert client(server).chat("m", [{"role": "user", "content": "hi"}]) == "Final answer."


def test_unfinished_thinking_is_an_error_not_an_answer():
    server = FakeServer({"/v1/chat/completions": {"choices": [{"message": {
        "content": "<think>still going"}}]}})
    with pytest.raises(LMStudioError, match="empty"):
        client(server).chat("m", [{"role": "user", "content": "hi"}])


def test_missing_key_gives_a_helpful_error_and_is_an_ollama_error():
    with pytest.raises(OllamaError, match="API key"):
        client(FakeServer(status=401)).chat("m", [{"role": "user", "content": "hi"}])


def test_structured_call_uses_json_schema():
    server = FakeServer({"/v1/chat/completions": {"choices": [{"message": {"content": REPLY}}]}})
    out = client(server).chat_json("m", [{"role": "user", "content": "x"}], OLLAMA_RESPONSE_SCHEMA)
    assert json.loads(out)["confidence"] == 0.55
    fmt = server.requests[-1][2]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["schema"] == OLLAMA_RESPONSE_SCHEMA


def test_provider_is_selectable_and_reports_receipt():
    assert adapter_from_name("lmstudio").adapter_name == "lmstudio"
    server = FakeServer({"/v1/chat/completions": {"choices": [{"message": {"content": REPLY}}]}})
    provider = LMStudioProvider(client=client(server))
    result = provider.complete("reason about this observation")
    assert result["ok"] is True
    assert result["adapter_name"] == "lmstudio"
    assert result["model_name"] == "google/gemma-4-26b-a4b-qat"   # the loaded one
    assert json.loads(result["raw_text"])["confidence"] == 0.55


def test_provider_failure_is_a_receipt_not_a_crash():
    provider = LMStudioProvider(model_name="m", client=client(FakeServer(status=500)))
    result = provider.complete("x")
    assert result["ok"] is False and "HTTP 500" in result["error"]
