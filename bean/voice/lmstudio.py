"""Local-only LM Studio conversation transport for BEAN.

A drop-in alternative to ``OllamaClient``: the same ``models()``,
``select_model()``, ``chat()`` and ``chat_json()`` methods, talking to LM
Studio's OpenAI-compatible server (default http://127.0.0.1:1234).

Same boundaries as the Ollama transport: loopback addresses only, workstation
HTTP proxies bypassed, bounded responses, no tools, no code execution, and no
automatic model downloads. Errors subclass ``OllamaError`` so every existing
``except OllamaError`` in BEAN handles LM Studio failures unchanged.

API key (only needed when LM Studio's "Require API key" setting is on), first
match wins:
  1. the ``api_key`` argument
  2. the ``BEAN_LMSTUDIO_API_KEY`` environment variable
  3. a file named ``lmstudio_key.txt`` in the repository root (git-ignored)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .ollama import OllamaError, validated_local_url

DEFAULT_URL = "http://127.0.0.1:1234"
KEY_FILE = Path(__file__).resolve().parents[2] / "lmstudio_key.txt"
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class LMStudioError(OllamaError):
    """A clear, user-facing LM Studio connection or reply failure."""


def validated_lmstudio_url(value: str) -> str:
    try:
        return validated_local_url(value)
    except ValueError:
        raise ValueError(
            "BEAN accepts only a local LM Studio HTTP address, such as http://127.0.0.1:1234"
        ) from None


def resolve_api_key(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit.strip() or None
    env = os.environ.get("BEAN_LMSTUDIO_API_KEY", "").strip()
    if env:
        return env
    try:
        text = KEY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text.splitlines()[0].strip() if text else None


def _final_text(message) -> str:
    """The user-facing answer, without any inline <think> block."""
    if not isinstance(message, dict) or not isinstance(message.get("content"), str):
        return ""
    text = message["content"]
    if "<think>" in text:
        text = _THINK.sub("", text)
        if "<think>" in text:          # reasoning ran out of room before an answer
            return ""
    return text.strip()


class LMStudioClient:
    def __init__(self, base_url: str = DEFAULT_URL, api_key: str | None = None,
                 timeout: int = 300, opener=None):
        self.base_url = validated_lmstudio_url(base_url)
        self.api_key = resolve_api_key(api_key)
        self.timeout = timeout
        # Do not use workstation HTTP proxy settings for local conversations.
        self._open = opener or build_opener(ProxyHandler({})).open

    # -- transport ---------------------------------------------------------
    def _json(self, route: str, body: dict | None = None, timeout: int | None = None) -> dict:
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = Request(self.base_url + route, data=payload,
                      method="GET" if payload is None else "POST", headers=headers)
        try:
            with self._open(req, timeout=timeout or self.timeout) as response:
                data = response.read(2_000_001)
        except HTTPError as exc:
            if exc.code == 401:
                raise LMStudioError(
                    "LM Studio asked for an API key. Put it in lmstudio_key.txt in the BEAN "
                    "folder (or set BEAN_LMSTUDIO_API_KEY), or turn off 'Require API key' "
                    "in LM Studio's server settings.") from None
            raise LMStudioError(f"LM Studio HTTP {exc.code}; check that the model is available") from None
        except (URLError, OSError, TimeoutError) as exc:
            raise LMStudioError(
                "Cannot reach LM Studio. Start its local server (Developer tab) on "
                + self.base_url + "."
            ) from exc
        if len(data) > 2_000_000:
            raise LMStudioError("LM Studio response exceeded the local size limit")
        try:
            result = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LMStudioError("LM Studio returned invalid JSON") from exc
        if not isinstance(result, dict):
            raise LMStudioError("LM Studio returned an invalid response object")
        if result.get("error"):
            err = result["error"]
            msg = err.get("message") if isinstance(err, dict) else err
            raise LMStudioError("LM Studio reported: " + str(msg)[:250])
        return result

    # -- models ------------------------------------------------------------
    def models(self) -> list[str]:
        """Model ids LM Studio can serve (downloaded), excluding embedding models."""
        entries = self._json("/v1/models", timeout=15).get("data", [])
        if not isinstance(entries, list):
            raise LMStudioError("LM Studio model list has an unexpected format")
        names = []
        for m in entries:
            name = m.get("id") if isinstance(m, dict) else None
            if isinstance(name, str) and name.strip() and "embed" not in name.lower():
                names.append(name.strip())
        return names

    def loaded_models(self) -> list[str] | None:
        """Chat models currently loaded in memory, or None if LM Studio doesn't say."""
        for route in ("/api/v0/models", "/api/v1/models"):
            try:
                result = self._json(route, timeout=15)
            except LMStudioError:
                continue
            entries = result.get("data") or result.get("models")
            if not isinstance(entries, list):
                continue
            loaded = []
            for m in entries:
                if not isinstance(m, dict) or m.get("type") == "embeddings":
                    continue
                name = m.get("id") or m.get("key")
                if (isinstance(name, str) and "embed" not in name.lower()
                        and (m.get("state") == "loaded" or m.get("loaded_instances"))):
                    loaded.append(name)
            return loaded
        return None

    def select_model(self, requested: str | None = None) -> str:
        """An explicit choice if available; otherwise the model already loaded in
        LM Studio, so BEAN never makes it load a second large model."""
        names = self.models()
        if requested:
            if requested not in names:
                raise LMStudioError(
                    f"Model {requested!r} isn't downloaded in LM Studio. "
                    "Check the model id in LM Studio's Developer tab.")
            return requested
        loaded = self.loaded_models() or []
        for name in loaded:
            if name in names or not names:
                return name
        if not names:
            raise LMStudioError("LM Studio has no chat model downloaded yet.")
        if len(names) == 1:
            return names[0]
        raise LMStudioError(
            "No model is loaded in LM Studio. Load one there first (or set "
            "BEAN_CHAT_MODEL to a model id) so BEAN doesn't pick a large one by surprise.")

    # -- chat --------------------------------------------------------------
    def chat(self, model: str, messages: list[dict]) -> str:
        if not model or not messages:
            raise ValueError("Model and conversation are required")
        result = self._json("/v1/chat/completions", {
            "model": model,
            "messages": messages,
            "stream": False,
            "temperature": 0.55,
            # Ollama's num_predict=220 cap is too tight for models that think
            # first; LM Studio counts reasoning tokens toward max_tokens.
            "max_tokens": 1500,
        })
        reply = _final_text(((result.get("choices") or [{}])[0]).get("message"))
        if not reply:
            raise LMStudioError("LM Studio supplied an empty conversational reply "
                                "(if the model 'thinks', try turning thinking off)")
        return reply[:6000]

    def chat_json(self, model: str, messages: list[dict], schema: dict | None = None) -> str:
        """Constrained JSON output for BEAN's structured reasoning layer."""
        if not model or not messages:
            raise ValueError("Model and conversation are required")
        result = self._json("/v1/chat/completions", {
            "model": model,
            "messages": messages,
            "stream": False,
            "temperature": 0.0,
            "max_tokens": 2048,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "bean_reply", "strict": True,
                                "schema": schema if schema is not None else {"type": "object"}},
            },
        })
        reply = _final_text(((result.get("choices") or [{}])[0]).get("message"))
        if not reply:
            raise LMStudioError("LM Studio supplied an empty structured reply")
        # Do not silently truncate JSON: keep the full response for parse-failure receipts.
        if len(reply) > 20000:
            raise LMStudioError("LM Studio structured reply exceeded size limit")
        return reply
