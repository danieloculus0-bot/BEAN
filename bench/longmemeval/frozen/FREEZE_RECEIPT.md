# LME-20261124-A01 dataset freeze receipt

- Frozen: 2026-12-01 (UTC), step S2 dataset portion only. No model calls, no scoring.
- Tool: `python -m bench.longmemeval.server_prepare` at branch commit `701fefed`, unchanged.
- Dataset: `xiaowu0162/longmemeval-cleaned` revision `98d7416c24c778c2fee6e6f3006e7a073259d48f`, `longmemeval_s_cleaned.json`, 277,383,467 bytes, SHA-256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` (matches pinned values).
- Manifest: `ids.json`, SHA-256 `938800aa17ba85bc63609a1f62c2640817425a921e552182c0bf553fbb7890bd`.
- Eval IDs: 50, seed 20261124. Dev IDs: 50, seed 20261125. Disjoint; all 500 dataset IDs listed.
- Independent checks: deterministic re-freeze produced an identical manifest; no answers or haystack text in the manifest; `bench/longmemeval` tests 15 passed.

| Question type | Eval | Dev |
| --- | ---: | ---: |
| multi-session | 9 | 8 |
| knowledge-update | 9 | 9 |
| single-session-user | 8 | 8 |
| single-session-assistant | 8 | 9 |
| single-session-preference | 8 | 8 |
| temporal-reasoning | 8 | 8 |

Known property, not re-rolled per protocol: abstention questions (`_abs`) are 6 of 50 in eval and 1 of 50 in dev. Stratification is by question type only. Report abstention accuracy separately in S6.

Remaining S2 work: pin answer model and judge digests, tokenizer revision, and write `study.json` via `bench.longmemeval.prepare` against protected endpoints.
