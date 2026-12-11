# LM Studio integration experiment

Source: Noel's two uploaded patches, commit `5e2e9ef1c8bda2508b34d7e39eb24c69f1a904fe`.

Applied the LM Studio patch followed by the chatbox layout patch to the exact source preimages. All 22 unified-diff hunks matched their source context. Original patches retained for provenance.

Scope: optional LM Studio chat and structured reasoning, existing Ollama defaults, bottom-anchored desktop input, local API key ignore rule, and offline fake-server tests. No new learning policy or scoreboard reward changes.

Evidence: source preimage hashes and patch context checked; both desktop features present. Python tests, actual LM Studio connection, Windows desktop interaction, and exact-head CI are not yet verified. No performance, learning, or consciousness result claimed.

Validation: run `python -m pytest bean/tests/test_lmstudio_provider.py -q` and the existing Ollama and full regression suites; exercise both backends and resize the Windows desktop. Compare failures against the parent revision before considering merge.

Rollback: revert the integration commit on this contribution branch. Do not merge into main until verified.
