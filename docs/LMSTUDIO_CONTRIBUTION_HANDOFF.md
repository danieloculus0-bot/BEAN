# LM Studio contribution: integration handoff

Status: PARTIAL SOURCE RECEIPT / NOT MERGE READY.

Source: contributor's technical change summary dated 2026-12-07. The root Python launcher was supplied as source and is committed on this branch. The Python changes and test source were described but not supplied. Do not treat this handoff as proof of implementation or test execution against this branch.

## Integration scope

- Add `bean/voice/lmstudio.py`: optional LMStudioClient compatible with OllamaClient methods models, select_model, chat and chat_json. Default loopback address http://127.0.0.1:1234; use OpenAI-compatible endpoints. Preserve Ollama defaults and error handling.
- Add `bean/reasoning/lmstudio_provider.py`: proposal-only LMStudioProvider with the existing structured response schema and success/failure receipt shape.
- Update `bean/voice/chat.py`: optional --backend {ollama,lmstudio}, BEAN_CHAT_BACKEND and --lmstudio-url. Keep Ollama default.
- Update `bean/reasoning/reasoning_engine.py`: register lmstudio adapter and reuse compact structured prompt.
- Update `bean_run.py`: accept BEAN_REASONING_PROVIDER=lmstudio without changing the existing local_llamacpp default.
- Update `install/windows/bean_desktop.py`: add Connect LM Studio alongside Connect local Ollama; share connection routine, use backend-neutral status text; pack input row at bottom first and reduce transcript requested height to 12 lines to prevent clipping.
- Ignore lmstudio_key.txt; never commit credentials.
- Add `bean/tests/test_lmstudio_provider.py` with offline fake-server coverage.

## Transport requirements

Keep loopback validation, proxy bypass and a 2 MB response limit. Do not allow implicit model downloads, tool execution or surprise model selection. Prefer an already loaded chat model; fail clearly if the selection is ambiguous. LMStudioError should subclass OllamaError. Chat token cap 1500; strip inline think blocks and reject incomplete reasoning. Use response_format json_schema for structured responses. Optional API key from BEAN_LMSTUDIO_API_KEY or ignored local lmstudio_key.txt; explain HTTP 401 without revealing keys. Support BEAN_LMSTUDIO_MODEL and BEAN_LMSTUDIO_URL.

## Verification and review

Contributor reported 15 offline tests and console stand-in server smoke test passing in a separate working tree. These results are not independently verified here. Desktop was compiled but not clicked through; existing Ollama regression suite and real LM Studio test were not run in the reported environment. Obtain actual source files or a Git patch from the contributor, apply against current branch, review diffs, run offline and existing regression tests, exercise Windows desktop and live local model, and record exact-head receipts before merge. No installers or publishing workflows are requested.

The launcher alone starts the existing desktop entry point; it does not add LM Studio support.
