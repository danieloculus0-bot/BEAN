# Genuine drawing practice: 7–8 December 2026

These are original outputs from BEAN's Python Core and SketchLab, running on a
Cloud workspace with real local Ollama inference. These runs were not executed
on Contabo. The owner supplied the subjects; the model supplied all geometry.

| Intended subject | Preserved attempts | Actual result |
| --- | --- | --- |
| [Dragon](bean-draw-practice-v1-fbc47dc11eea4e2d90bfb616b1d1bd14/run.json) | 2 | Both failed circle bounds validation; no SVG or PNG exists. |
| [Sunflower field](bean-draw-practice-v1-d58af111fafa4068b0eabe407d7eb8ae/run.json) | 2 | Both rendered; selected attempt 2 remains unrecognizable as the intended subject in host image review. |
| [Mountain range](bean-draw-practice-v1-45e87dc81f0242d2976589a61074cb5b/run.json) | 2 | Both rendered; selected attempt 1 remains unrecognizable as the intended subject in host image review. |

All four rendered drafts are in the dated gallery histories. The zero-image
dragon failure is archived here and does not increase the artwork count.
Original raw prompts, replies, errors, textual critiques, image-model reports,
selection replies and receipts are retained unchanged in each linked folder.

The [separate audit](audit-2026-12-07.json) checks all source/runtime hashes,
reply bindings and artifact hashes, reproduces the SVGs from the retained
model geometry, and reproduces the PNG pixels with safe CairoSVG rasterization.
Its host visual observations are model observations, not human review or
independently authenticated ground truth.

The sunflower second attempt exposes an evaluator false positive: Gemma's
blind description and target-aware recognized-subject text say "battery", and
its prose says the context does not align with a sunflower field, yet it reports
`matches_subject=true`, recognition 4 and satisfaction. That original report is
preserved. Its positive score does not establish successful subject recognition.
Neither the four images nor these scores show artistic improvement.

Within-run errors and image feedback reached the revision prompts. Prior-session
memory was empty for these three initial subject sessions. A subsequently found
planning-input omission is repaired for future runs: planning now receives the
same retained precedents already supplied to geometry generation. These original
runs are not relabeled as exercising that repair. No model weights changed;
retained learning and generalization remain unproven without matched controls.

## Models and source

- Artist: `qwen2.5:3b`, digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`.
- Actual PNG evaluator: `gemma3:4b`, digest `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`.
- Ollama: `0.40.21`; preview renderer: CairoSVG `2.8.2`.
- Verified native raster stack: Debian 13, `libcairo2=1.18.4-1+b1`,
  `libpixman-1-0=0.44.0-3`, cairocffi `1.7.1`, Pillow `13.0.0`.
- Original execution source: `0f9b8746c4f19a480759d5c1d14d04c177fd9c12`.
- Dedicated public-art SQLite/SHA journal; no primary Core history is exported.
- Subject source: `human`; execution: `live_model`; no synthetic inference fallback.

## Reproduction command

Run from the recorded source with those legitimate model digests installed.
These are the commands used for each serial practice pass; choose a fresh output
root and dedicated ART-only database to reproduce rather than overwrite originals.
Rotation persists through the journal. Three initial passes attempted dragon,
sunflower and mountains, respectively.

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

The wrapper's local `published` state means a checked local gallery staging
swap. Actual public publication requires a merged change, successful Pages
deployment and a separate HTTP/artifact/browser sweep. It is not inferred from
the local state or an open PR.

Strict pixel replay depends on the native renderer build as well as the Python
package version. An Ubuntu 26.04 CI run rejected historical previews despite
reporting the same Cairo numeric version. Drawing and health workflows now pin
the canonical Debian renderer stack and print/assert its versions; original
SVG/PNG bytes and strict RGB comparisons remain unchanged.

## 8 December: next dragon practice

[Run receipt](bean-draw-practice-v1-fc7fede16163495ea70915bb024054c1/run.json)
and [failure review](bean-draw-practice-v1-fc7fede16163495ea70915bb024054c1/failure-review.json).
This serial pass used source `852cb801282b5cda6118607a25115fce5debbdab`, the same
real artist/evaluator configuration and the retained dedicated journal. Both
preserved attempts failed the same circle bounds check: `r=30`, `cy=230` gives
bottom `260`; the legal maximum `cy=226` was reported explicitly. No SVG or PNG
exists, no image review occurred and no gallery artwork was added for this run.

The actual geometry prompt included both older dragon errors. The first planning
prompt omitted that prior-session evidence, while the second planning prompt
received the new within-run error. The planning-input repair in this publication
was made in a separate checkout and was not exercised by this frozen run.
This result does not demonstrate improvement from recall or the bounds guidance.
Both raw replies and the failure are retained. Rotation next selects sunflower.

The exact invocation was the reproduction command above with the executable
source path changed to
`/workspace/BEAN-coached-source/scripts/run_bean_draw_practice.py`; all arguments
and model/provider environment values were unchanged.
