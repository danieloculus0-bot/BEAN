"""Opt-in local LM Studio reasoning provider for BEAN.

Mirrors ``OllamaProvider``: a proposal-only LLM adapter, not an action
executor. Uses the loopback-only ``LMStudioClient`` transport and the same
structured response schema as the Ollama path.

Environment:
  BEAN_LMSTUDIO_URL    default http://127.0.0.1:1234
  BEAN_LMSTUDIO_MODEL  default: whichever chat model is loaded in LM Studio
  BEAN_LMSTUDIO_API_KEY (or lmstudio_key.txt) only if LM Studio requires a key
"""
from __future__ import annotations

import os

from ..voice.lmstudio import DEFAULT_URL, LMStudioClient
from .llm_adapter import LLMAdapterBase
from .prompt_builder import OLLAMA_RESPONSE_SCHEMA


class LMStudioProvider(LLMAdapterBase):
    adapter_name = "lmstudio"

    def __init__(self, model_name: str | None = None, client=None, timeout_seconds: int = 300):
        self.client = client if client is not None else LMStudioClient(
            base_url=os.environ.get("BEAN_LMSTUDIO_URL", DEFAULT_URL),
            timeout=timeout_seconds,
        )
        # Resolved lazily so constructing the provider never needs LM Studio running.
        self._requested = model_name or os.environ.get("BEAN_LMSTUDIO_MODEL") or None
        self.model_name = self._requested or "lmstudio-loaded-model"

    def _model(self) -> str:
        if self._requested:
            return self._requested
        self.model_name = self.client.select_model(None)
        return self.model_name

    def complete(self, prompt: str, context: dict | None = None) -> dict:
        try:
            model = self._model()
            raw_text = self.client.chat_json(
                model,
                [{"role": "user", "content": prompt}],
                schema=OLLAMA_RESPONSE_SCHEMA,
            )
            if not raw_text:
                raise ValueError("LM Studio returned an empty structured reply")
            return {
                "ok": True,
                "raw_text": raw_text,
                "adapter_name": self.adapter_name,
                "model_name": model,
                "local_inference": True,
                "external_cost_usd": 0,
            }
        except Exception as exc:
            # Same contract as OllamaProvider: record an unavailable-provider
            # proposal instead of accepting a missing model response as fact.
            return {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "adapter_name": self.adapter_name,
                "model_name": self.model_name,
                "local_inference": True,
                "external_cost_usd": 0,
            }
