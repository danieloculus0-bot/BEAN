# Genuine drawing practice: 7–8 December 2026

Database files are excluded from the current Pages export.
[Historical journal retention](../withheld-journals.json) records the hashes
of 16 older drawing journals preserved unchanged in authorized private storage.
Original artwork and receipts remain unchanged. Their prior Git history is
unchanged too; excluding them from Pages does not erase that history. These
historical journals must not be restored into the dedicated practice journal.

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

## 8 December, 07:06 UTC: sunflower continuation

[Original run receipt](bean-draw-practice-v1-4261c0dc7cd9478fb71bea4eab3bf4b9/run.json),
[byte/pixel audit](audit-2026-12-08-sunflower.json),
[host image observations](host-review-2026-12-08-sunflower.json) and
[public scope review](scope-review-2026-12-08-sunflower.json).
Run `bec4a805-4be6-4ac9-8969-92e98280a7c0` used clean source
`09670f02f238159d0238399919893dc26a860ea7`, the same real Qwen/Gemma model digests
listed above, and the dedicated ART journal. Execution was in Cloud, not Contabo.
The owner supplied the subject; Qwen supplied all geometry. Both drafts rendered.

| Attempt | Original artifacts | Gemma scores: coherence / recognition / composition | Actual result |
| --- | --- | --- | --- |
| 1 | [PNG](bean-draw-practice-v1-4261c0dc7cd9478fb71bea4eab3bf4b9/attempt_01.png), [SVG](bean-draw-practice-v1-4261c0dc7cd9478fb71bea4eab3bf4b9/attempt_01.svg) | 3 / 0 / 3 | Rows of circles; actual targeted image review rejects the sunflower claim. |
| 2 | [PNG](bean-draw-practice-v1-4261c0dc7cd9478fb71bea4eab3bf4b9/attempt_02.png), [SVG](bean-draw-practice-v1-4261c0dc7cd9478fb71bea4eab3bf4b9/attempt_02.svg) | 2 / 0 / 3 | Overlapping circle cluster; actual targeted image review rejects the sunflower claim. |

These are unverified model scores, not human grades. Both targeted reports have
`matches_subject=false`, forcing normalized recognition zero under v2. The
artist selected attempt 2 and described flower, leaf and grass details; those
details are not established by the actual image in host review. Selection is
retained unchanged and does not establish improvement. Both textual critics
reported `satisfied=false` with empty `changes`. The complete original artist
calls, critiques, image reports and selection remain in the linked run folder.

This run exercised the planning-memory repair: two prior sunflower records
were actually supplied to the first plan and geometry, and the model explicitly
acknowledged the earlier failure. The first new negative image report reached
both revision prompts in full. The new plan cited that failure and changed the
layout, but the second image still did not establish the intended subject.
Feedback delivery is verified; successful recognition and retained learning are
not. The unverified model score change is -1 / 0 / 0, not a demonstrated benefit.

A separate future repair increases the feedback summary cap from 240 to 400
characters within the unchanged 2400-character memory budget, preserving the
late mismatch explanation in both prior moderate-length sunflower reviews.
That change was made in the publication checkout and was **not exercised by
these frozen-source images**. Longer recent summaries can reduce space for
older records. No scores, original replies, geometry or weights were changed.
No matched held-out learning/generalization result is available for this pass.

A final export check also found older compressed SQLite journals in the
preexisting gallery. Their exact bytes were retained privately before removal
from the current export. The wrapper now rejects SQLite filenames and raw or
gzip SQLite signatures before provider access and before publication, including
old destination files. This guard was added after the frozen run; it does not
change its original receipts or artwork.

The dedicated journal reached 37 verified ART events and was privately backed
up with exact remote-byte, compressed/decompressed SHA-256 and restored SQLite
scope checks. No database is exported here. Rotation next selects mountains.

Exact command used:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-sunflower-publish/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 8 December, 19:10 UTC: mountain continuation

[Original run receipt](bean-draw-practice-v1-578e1932ae644c50932a0272e1bd4630/run.json),
[byte/pixel audit](audit-2026-12-08-mountains.json),
[host image observations](host-review-2026-12-08-mountains.json) and
[public scope review](scope-review-2026-12-08-mountains.json).
Run `55956536-c061-4992-bfe2-a6e6ea2a1bc5` executed 19:10–19:41 UTC in Cloud
with clean source `cd2e67e83c0c63e635077b37987d60ba18a1b833` and the same real
Qwen/Gemma digests listed above. The owner supplied the mountain subject;
Qwen supplied every component and coordinate. Both original drafts rendered.

| Attempt | Original artifacts | Gemma scores: coherence / recognition / composition | Actual observations |
| --- | --- | --- | --- |
| 1 | [PNG](bean-draw-practice-v1-578e1932ae644c50932a0272e1bd4630/attempt_01.png), [SVG](bean-draw-practice-v1-578e1932ae644c50932a0272e1bd4630/attempt_01.svg) | 4 / 4 / 3 | Three strokes form wedges; no recognizable mountain range established in host-model review. Gemma describes two triangles but incorrectly marks a subject match. |
| 2 | [PNG](bean-draw-practice-v1-578e1932ae644c50932a0272e1bd4630/attempt_02.png), [SVG](bean-draw-practice-v1-578e1932ae644c50932a0272e1bd4630/attempt_02.svg) | 3 / 0 / 3 | Horizontal bars, dividers and circles; host-model review does not establish mountains. Gemma identifies a brick wall and rejects the claim. |

These are fallible image-model scores, not human grades. The first targeted
prompt correctly names mountains, but Gemma's positive `matches_subject=true`
and recognition 4 contradict its own recognized subject and prose. The second
targeted report has `matches_subject=false`; its raw recognition 4 is retained,
while v2 correctly normalizes recognition to zero. The numeric decrease does
not establish artistic regression because the first positive is unreliable.

Both textual critics say `satisfied=false` with empty `changes`. The artist
selected attempt 1 and claimed visible mountain features unsupported by host
image inspection. All seven artist replies, both actual PNG reviews and the
selection remain unchanged. No human or independently authenticated visual
evaluation occurred.

Two earlier mountain trials reached both first planning and geometry in a
2354-character context. The newest prior feedback is retained in full; the
older feedback is shortened within the shared 2400-character budget. The
complete new first-attempt correction reached both revision prompts. The
revised plan acknowledged simple geometry instead of mountains, despite the
positive image report, but its rendered revision still misses the subject.
Feedback delivery is verified; artistic improvement, retained learning and
generalization are not. No model weights changed or matched held-out controls
ran in this practice pass.

A separate future repair gives planning the existing renderer's black-outline,
white-canvas, supported-primitive and bounds limits. Earlier plans request
unsupported colors and lighter shades. The model still chooses all geometry.
These frozen-source drafts do **not** exercise that repair; its artistic benefit
remains unproven. The sparse first reply was complete, not token-truncated,
and both original SVGs and safe PNG pixels replay exactly.

The dedicated journal reached 43 verified ART events. Its private checkpoint
passed exact remote-byte, compressed/decompressed hash and actual SQLite
ART-only restore checks. No database is exported. Rotation next selects dragon.

Exact command used, from the recorded clean source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-mountains-publish/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 9 December, 01:12 UTC: dragon continuation

[Original run receipt](bean-draw-practice-v1-32941e17e74748cab2e46b6387aecffb/run.json),
[byte/pixel audit](audit-2026-12-09-dragon.json),
[host image observations](host-review-2026-12-09-dragon.json) and
[public scope review](scope-review-2026-12-09-dragon.json).
Run `0ee746a3-47fd-4491-a26c-2ed88a06cc78` executed 01:12–01:24 UTC in Cloud
at clean source `e08d407a1671024d1bed92c93d46182fb1e955eb`, with the real
Qwen artist and Gemma PNG reviewer digests listed above. The owner supplied
the dragon subject; Qwen chose all geometry. Both original drafts rendered.

| Attempt | Original artifacts | Gemma scores: coherence / recognition / composition | Actual observations |
| --- | --- | --- | --- |
| 1 | [PNG](bean-draw-practice-v1-32941e17e74748cab2e46b6387aecffb/attempt_01.png), [SVG](bean-draw-practice-v1-32941e17e74748cab2e46b6387aecffb/attempt_01.svg) | 2 / 0 / 2 | Three circles and short strokes; no recognizable flying dragon established in host-model review. |
| 2 | [PNG](bean-draw-practice-v1-32941e17e74748cab2e46b6387aecffb/attempt_02.png), [SVG](bean-draw-practice-v1-32941e17e74748cab2e46b6387aecffb/attempt_02.svg) | 3 / 0 / 3 | Same coordinates and layout, with a duplicate stroke removed; intended subject still not established. |

Both actual image reviews identify a bicycle and reject the dragon claim with
`matches_subject=false`; v2 normalizes recognition to zero. The bicycle label
and other scores are fallible model judgments, not authenticated ground truth.
The modest numeric increases do not establish artistic improvement. The second
geometry is exactly the first six primitives of attempt 1; its seventh primitive
was a duplicate. Changed PNG hashes do not imply a new composition.

Both textual critics report `satisfied=false` with empty `changes`. The artist
selected attempt 2 and claimed a recognizable flying dragon in Chinese. That
claim is unsupported by host image inspection and both image-model reports.
The original selection, all seven artist replies and both image reports remain
unchanged; no human or independently authenticated visual evaluation occurred.

This genuine run exercised PR #591's renderer constraints in both planning
prompts. Four prior dragon failures reached planning and geometry in an exact
1508-character context. A preflight audit found that the 120-character error
summary clipped legal-coordinate guidance from the two recent bounds failures,
despite room in the shared budget. The complete 1945-character current
correction, including the negative image report, reached both revision prompts.
The new plan nevertheless focused on old bounds failures rather than the
current subject mismatch. Delivery worked; useful recognition-driven revision
was not established.

Both new drafts pass bounds and render, whereas the four preceding retained
dragon attempts failed bounds without PNGs. Source changed and there are no
matched controls, so this does not establish a causal planner or memory benefit.
No artistic improvement, retained learning, generalization or weight update is
claimed.

A separate future repair retains up to 400 error characters within the same
2400-character shared budget, keeping newest records first and shortening or
dropping older records when necessary. The four original prior dragon errors
fit intact in 1660 characters under that repair; it does not invent missing
guidance in the oldest errors. A separate-process regression checks full bounds
guidance reaching planning and geometry without modifying original trials.
These frozen-source images do **not** exercise the error-summary repair.

The dedicated journal reached 49 verified ART events and passed private exact
remote-byte, compressed/decompressed hash and actual SQLite ART-only restore
checks. No database is exported. Rotation next selects sunflower.

Exact command used, from the recorded clean source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-dragon-publish/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 9 December, 07:13 UTC: sunflower continuation

[Original run receipt](bean-draw-practice-v1-6c42398f4a13434d9c5aa2a765bbde1b/run.json),
[byte/pixel audit](audit-2026-12-09-sunflower-0706.json),
[host image observations](host-review-2026-12-09-sunflower-0706.json) and
[public scope review](scope-review-2026-12-09-sunflower-0706.json).
Run `e4ea5cfb-bcc8-48b9-b5f9-0ae5b3bc6fa1` executed 07:13–07:30 UTC in Cloud
at clean source `aa8f5909b6b75d50cfb92a84146ba8202f199d41`, using the same real
Qwen/Gemma digests listed above. The owner supplied the sunflower subject;
Qwen supplied all geometry. Both original SVG/PNG drafts rendered.

| Attempt | Original artifacts | Gemma scores: coherence / recognition / composition | Actual observations |
| --- | --- | --- | --- |
| 1 | [PNG](bean-draw-practice-v1-6c42398f4a13434d9c5aa2a765bbde1b/attempt_01.png), [SVG](bean-draw-practice-v1-6c42398f4a13434d9c5aa2a765bbde1b/attempt_01.svg) | 2 / 0 / 3 | Diagonal short strokes and four large overlapping circles; no sunflower field established in host-model review. |
| 2 | [PNG](bean-draw-practice-v1-6c42398f4a13434d9c5aa2a765bbde1b/attempt_02.png), [SVG](bean-draw-practice-v1-6c42398f4a13434d9c5aa2a765bbde1b/attempt_02.svg) | 3 / 0 / 3 | Same circle coordinates and a shorter sequence of earlier strokes; intended subject still not established. |

The first plan lists 30 primitives, including two circles that would exceed
the right edge if rendered literally. Its actual geometry reply contains 24
valid primitives. The second reply contains 16 unchanged-coordinate primitives
from the first: 12 earlier diagonal strokes and the same four circles. Eight
strokes were removed; no new coordinates or subject features were added.
Its own five-component revised plan is not faithfully implemented either.
Both original plans and geometry replies remain unchanged.

Both actual Gemma reviews have `matches_subject=false`, forcing normalized
recognition zero under v2. The first labels the image a spiral staircase;
even its target-aware feedback discusses staircase function instead of
sunflower evidence. The second labels it stacked concentric circles and
explicitly rejects the sunflower claim, despite raw targeted recognition 4.
These labels and scores are fallible model judgments. The actual circles have
equal radii and offset centers, not increasing radii or a shared center.

Both textual critics report `satisfied=false` with empty `changes`. The artist
selected attempt 2, claiming increasing circle sizes, seeds, stems and breeze
details unsupported by the geometry and host image review. All seven original
artist replies, both image reports and selection are retained. No human or
independently authenticated visual evaluation occurred. The one-point model
coherence increase does not establish artistic improvement.

Four prior sunflower trials were available; the bounded context retained the
two newest in 2398 of 2400 characters. The latest feedback was shortened from
409 to 400 characters, and the older from 331 to 200; both retain structured
`matches_subject=false` and recognition zero. The complete 3036-character
current correction reached both revision prompts. This verifies delivery,
not helpful use, retained learning or generalization. No model weights changed
and no matched held-out controls ran in this pass.

A separate future repair removes the blind review's hypothesis and scores
from the target-aware request. Earlier target replies sometimes evaluated
their own blind label instead of the requested subject. The new conditioning
is labeled `blind_then_targeted_min_v3`; it retains both actual PNG requests,
minimum score aggregation and false-match recognition zero. Historical v1/v2
receipts remain unchanged and readable; mixed protocol comparisons remain
ineligible. This addresses an avoidable anchoring risk, not a proven causal
explanation or demonstrated review-quality improvement. These frozen-source
drafts and their v2 reviews do **not** exercise the future v3 repair.

The dedicated journal reached 55 verified ART events. Its private checkpoint
passed exact remote-byte, compressed/decompressed hash and actual SQLite
ART-only restore checks. No database or machine-resource receipt is exported.
Rotation next selects mountains.

Exact command used, from the recorded clean source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-sunflower-publish-20261209-0706/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 12 December, 13:14 UTC: mountains continuation

[Original run receipt](bean-draw-practice-v1-fe5dcf95102f4e3cbfaac8dae9b9b437/run.json),
[byte/pixel audit](audit-2026-12-12-mountains.json),
[host image observations](host-review-2026-12-12-mountains.json) and
[public scope review](scope-review-2026-12-12-mountains.json).
Run `4897b8a9-e4a2-4c25-9dcb-8b8c1e018dbf` executed 13:14–13:25 UTC in Cloud
at clean source `c4496703ed19df3bcdce80bccf30a6299b3f9425`. The owner supplied
the mountain subject; real Qwen supplied every coordinate. Artist
`qwen2.5:3b` digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`
and actual PNG evaluator `gemma3:4b` digest
`68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
were verified before execution. Both drafts fit bounds and rendered.

| Attempt | Original artifacts | Gemma coherence / recognition / composition | Direct host-model observations |
| --- | --- | --- | --- |
| 1 | [PNG](bean-draw-practice-v1-fe5dcf95102f4e3cbfaac8dae9b9b437/attempt_01.png), [SVG](bean-draw-practice-v1-fe5dcf95102f4e3cbfaac8dae9b9b437/attempt_01.svg) | 1 / 0 / 1 | Two separated circles above a horizontal line; no mountain range established. |
| 2 | [PNG](bean-draw-practice-v1-fe5dcf95102f4e3cbfaac8dae9b9b437/attempt_02.png), [SVG](bean-draw-practice-v1-fe5dcf95102f4e3cbfaac8dae9b9b437/attempt_02.svg) | 0 / 0 / 0 | The same motif shifted upward, with a shorter collinear stroke hidden by the long line; no mountain range established. |

The second geometry changes three primitives to four. Both circles and the
horizontal line move upward; the right circle also moves left. The added
short line overdraws part of the existing horizontal line. The revised plan
had repeated the first geometry, while the actual geometry changed positions.
No hand-supplied or repaired coordinates were substituted.

Both actual-image reports genuinely use `blind_then_targeted_min_v3`: each
receives the original PNG; the separate target request receives the mountain
claim without the blind label, observations or scores. Both targeted replies
explicitly reject the mountain claim with `matches_subject=false`. Both blind
replies instead rate simple circles 4/4/4 despite the concrete-subject rubric,
and misstate their relation to the line. Those fallible judgments are retained,
not promoted into visual truth. This exercises the earlier v3 repair; it does
not establish improved evaluator accuracy or a causal explanation of failure.

All seven artist replies are retained. Both coordinate-only critics report
`satisfied=false` with empty changes. The artist selects attempt 2, claiming
that two circles and a horizontal line better depict snow-covered mountains.
The actual pixels and both target-image reports contradict that claim. No
human or independently authenticated visual evaluation occurred.

Four earlier mountain trials were available; the two newest complete summaries
occupy 2376 of 2400 characters. Exact recall reaches planning and geometry,
including the earlier negative brick-wall report and unchanged false-positive
triangle judgment. The complete 1532-character current correction reaches both
revision prompts. Delivery is proven; useful subject correction is not.
No artistic improvement, retained-learning benefit, generalization or weight
update is established. No matched frozen/no-memory held-out controls ran in
this pass, and V2/V3 scores are not treated as matched learning evidence.
There is no demonstrated feedback-delivery defect to repair in this run.

Both original SVGs replay exactly, and their PNGs match safe canonical Cairo
rasterization pixel-for-pixel. Original files and receipts remain unchanged.
The dedicated journal reached 61 verified ART events; its approved private
checkpoint passed exact remote-byte/Git-blob, gzip/base64/hash and temporary
SQLite ART-only restore checks. No database, service log or machine-resource
receipt is exported. Rotation next selects dragon.

Exact command used from the clean execution source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-mountains-publish-20261212/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 12 December, 19:09 UTC: dragon failure retained, no new images

[Unchanged run receipt](bean-draw-practice-v1-fd162de8f3e54bc39ede55e1e297e011/run.json),
[first attempt and bounds error](bean-draw-practice-v1-fd162de8f3e54bc39ede55e1e297e011/attempt_01.json),
[first original replies](bean-draw-practice-v1-fd162de8f3e54bc39ede55e1e297e011/attempt_01.raw.json),
[second failed attempt](bean-draw-practice-v1-fd162de8f3e54bc39ede55e1e297e011/attempt_02.json),
[partial public inventory](bean-draw-practice-v1-fd162de8f3e54bc39ede55e1e297e011/withheld-files.json),
[evidence audit](audit-2026-12-12-dragon-1906.json),
[host evidence observations](host-review-2026-12-12-dragon-1906.json) and
[scope review](scope-review-2026-12-12-dragon-1906.json).

Run `0a7c41f6-381f-431a-91e2-dcea7a3471c1` genuinely executed 19:09:22–19:23:32 UTC
in Cloud at clean source `114da03ab21a675b6097fbecc21d8455e27c5fce`. The owner
selected dragon; Qwen generated all instructions and geometry. Artist
`qwen2.5:3b` digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`
was verified before execution. Gemma3:4b was configured and its identity verified,
but no rendered image reached it. **This pass produced zero SVGs and zero PNGs.**
The gallery retains its previous 26 live drafts and two separate fixtures.
No placeholder, clipped geometry or synthetic preview was substituted.

| Attempt | Actual outcome | Retained evidence |
| --- | --- | --- |
| 1 | Bounds validation failed before rendering. | Original plan, 22-primitive geometry reply, exact error, sidecar and hashes. |
| 2 | The planning request returned no usable reply after 600 seconds; no geometry call followed. | Original failed provider response, sidecar, model-call hash and run receipt. |

The first plan lists 24 repetitive line/circle components and describes dragon
features that its numbers do not establish. Actual geometry contains 22
primitives. Its fourth primitive is a circle whose right bound is 382 on a
256-wide canvas; the recorded error includes the legal center intervals for
its chosen radius. The validator rejected it without moving or resizing it.

All three model calls are retained: two successful replies and one failed
response. There were no textual critic, selector or pixel-review calls.
Their scores and visual quality are unavailable, not zero. The old transport
message conflates several failures and mentions a default endpoint rather
than the configured one. Elapsed time, an active-worker observation and local
service-log timing are consistent with a timeout, but the original exception
class was discarded by that wrapper and cannot be independently recovered.
Original responses and errors remain unchanged; no completed revision or
precise historical timeout classification is invented.

Six prior dragon trials were stored. The exact two-newest 2220-character
context reaches first planning and geometry, and second planning. Older four
bounds failures remain stored but do not fit this effective context. The
complete 2056-character first-error/previous-response correction reaches
second planning intact. No second geometry request occurred, so delivery to
that stage is not claimed. Earlier bicycle judgments remain fallible prior
image reports, not reviews of this failed run. No artistic improvement,
retained learning, generalization, weight update or matched control is shown.

Both old sidecars incorrectly say no pixel evaluator was configured, although
Gemma was configured and no PNG was available. A bounded **future-only** repair
now distinguishes absent verified previews, unfinished reviews and unusable
reviewer reports. A separate future transport diagnostic repair distinguishes
typed timeouts from other errors without inventing a default endpoint.
Request budgets, endpoint validation, model options and geometry are unchanged.
Synthetic regression tests exercise those repairs; this frozen-source run
exercises neither. Both original misleading diagnostics remain preserved.

The existing generic-text scope check rejects endpoint-like diagnostic text
in two raw files. All eight original files, including those two files and the
operational record, are retained verbatim in the owner-authorized
[private drawing archive](https://github.com/danieloculus0-bot/Proprietary-and-Confidential/blob/main/bean-draw-state/failed-practice/bean-draw-practice-v1-fd162de8f3e54bc39ede55e1e297e011.json)
(owner authentication required). Five public-safe originals are copied here
unchanged, with a hash-only inventory identifying withheld outputs. No raw
file was redacted or rewritten. Exact remote bytes, compression hashes and
restored eight-file contents were verified. This conservative scope rejection
does not establish a secret or privacy incident. No database or runtime/service
log is exported. The dedicated ART journal reached 67 verified events and its
separate approved private checkpoint passed exact remote/hash/SQLite restore
checks. Rotation next selects sunflower.

Exact command used from the recorded frozen execution source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-dragon-publish-20261212-1906/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 13 December, 07:11 UTC: sunflower bounds correction, subject still rejected

[Original run receipt](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/run.json),
[first failed attempt](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/attempt_01.json),
[original model calls](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/model_calls.json),
[byte/pixel audit](audit-2026-12-13-sunflower-0706.json),
[host image observations](host-review-2026-12-13-sunflower-0706.json) and
[public scope review](scope-review-2026-12-13-sunflower-0706.json).
Run `b9daba90-72c3-4c00-b0b0-496de7c39dfc` genuinely executed 07:11:33–07:20:05 UTC
in Cloud at clean source `c32a413696fe61d1071d97e0e64b79397a4abae9`. The owner
supplied the sunflower subject; the configured real Qwen generated all geometry.
Artist `qwen2.5:3b` digest
`357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`
and PNG evaluator `gemma3:4b` digest
`68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
were verified before execution.

| Attempt | Original evidence | Actual outcome |
| --- | --- | --- |
| 1 | [Sidecar/error](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/attempt_01.json), [raw replies](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/attempt_01.raw.json) | Bounds failure before rendering; no SVG, PNG, critic or pixel review. Scores unavailable, not zero. |
| 2 | [PNG](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/attempt_02.png), [SVG](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/attempt_02.svg), [vision receipt](bean-draw-practice-v1-fe77f91f698a45149e13dc37c63bc7f6/attempt_02.vision.json) | Valid circle, square and horizontal line; sunflower field not established in direct host-model review. Gemma normalized coherence/recognition/composition 3 / 0 / 3, matches_subject=false. |

The first plan lists five components. Its actual four-primitive geometry has
an offset circle extending to x=304 on the 256-wide canvas. The validator
retains the exact error and legal center intervals for the chosen radius.
The revision removes that fourth circle and retains the first three primitives
with identical coordinates: one horizontal line, one centered large circle
and one centered square. Bounds correction is observed, with no host coordinate
repair. No first PNG exists for a visual before/after comparison. The resulting
image does not establish flowers, a field or a breeze in host-model inspection.

Six earlier sunflower trials were available. The two newest bounded summaries
occupy 2310 of 2400 characters, SHA256
`44808a3f6fe78b92742f4f4f940f568dd7c215c7ef7efc6fdb0e112a4f42d1a5`.
The newest feedback and observations fit intact; the older retained feedback
was shortened from 369 to 200 characters and observations from 180 to 80.
This exact context reaches both plans and both geometry requests. The complete
783-character first-error/previous-response correction reaches both revision
prompts unchanged. The revised plan refers to reviewer recognition, but no
reviewer saw the first current attempt because it never rendered. Older image
reports are separate prior evidence. These checks prove delivery and a changed
response to bounds failure; they do not establish a causal retained-learning
benefit or useful subject correction.

Only the second attempt has an actual Gemma V3 review. Both requests receive
the original PNG; the target request contains the sunflower claim without the
blind label or scores. The blind report recognizes a square inside a circle
and scores 4/4/3 despite the concrete-subject rubric. The target explicitly
rejects the sunflower field and breeze, with matches_subject=false and
normalized 3/0/3. Its line description is incomplete relative to the observed
full-width line. These remain fallible, unauthenticated model judgments.

All six original artist replies are preserved. Only attempt 2 has a textual
critic: satisfied=false with empty changes. The selector chooses the only
valid attempt 2 but falsely says it was marked satisfactory by independent
verification and that subject recognition aligns. Its complete actual input
contains host_reported_not_satisfactory, satisfactory=false, matches_subject=false,
recognition zero, independently_authenticated=false and independent_visual_verification=false.
The selector cannot inspect pixels. Its claim is retained verbatim and is
contradicted by the actual evidence; it is not a verification finding.

This C32 run genuinely exercises PR600's missing-preview reason: attempt 1
correctly records `No verified PNG available for pixel review` with a configured
evaluator. All six text calls succeeded; no transport-timeout diagnostic path
was exercised. No drawing prompt or source code changed for this pass. No
human evaluation, independent visual authentication, model-weight update,
artistic improvement, retained learning or generalization is established.
No matched frozen/no-memory held-out controls ran here.

One original SVG/PNG and all 11 exportable original files remain unchanged,
including the first failure, raw replies, image report, selection and receipts.
SVG byte replay and safe canonical Cairo PNG pixel replay pass. The gallery
adds only the rendered attempt, taking live drafts from 26 to 27; two scripted
fixtures stay separate. The dedicated ART journal reached 73 verified events;
its approved private checkpoint passed exact remote/Git-blob, gzip/base64/hash
and temporary SQLite ART-only restore checks. No database, operational
practice record, machine-resource receipt, helper or service log is exported.
Rotation next selects mountains.

Exact command used from the recorded clean execution source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-sunflower-publish-20261213-0706/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```

## 13 December, 19:23 UTC: mountains bounds correction, circles still rejected

[Original run receipt](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/run.json),
[first failed attempt](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/attempt_01.json),
[original model calls](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/model_calls.json),
[byte/pixel audit](audit-2026-12-13-mountains-1906.json),
[host image observations](host-review-2026-12-13-mountains-1906.json) and
[public scope review](scope-review-2026-12-13-mountains-1906.json).
Run `03783a99-17ea-48c2-a78f-8c8b8c512144` genuinely executed
19:23:06–19:31:27 UTC in Cloud at clean source
`7f1d66618e95616aa745a93e59e48137423285c3`. The owner supplied the mountain
subject; the configured real Qwen generated every component and coordinate.
Artist `qwen2.5:3b` digest
`357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`
and PNG evaluator `gemma3:4b` digest
`68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
were verified before execution.

| Attempt | Original evidence | Actual outcome |
| --- | --- | --- |
| 1 | [Sidecar/error](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/attempt_01.json), [raw replies](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/attempt_01.raw.json) | Bounds failure before rendering; no SVG, PNG, critic or pixel review. Scores unavailable, not zero. |
| 2 | [PNG](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/attempt_02.png), [SVG](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/attempt_02.svg), [vision receipt](bean-draw-practice-v1-4ea0d53d98c841bc85afb6425a9d8505/attempt_02.vision.json) | Two vertically separated circles and a line at the bottom paper boundary; mountain range not established in direct host-model review. Gemma normalized coherence/recognition/composition 1 / 0 / 1, matches_subject=false. |

The first plan has three components and explicitly describes circles as
mountain peaks. Its actual four-primitive geometry contains horizontal lines
at y=0 and y=256, plus radius-32 circles centered at (128,0) and (128,256).
The validator reports primitive 2's bounds `(96,-32,160,32)` and the legal
center intervals `32..224`. Both circles extend beyond the canvas.
The revision removes the top boundary line and moves both circle centers
inward, to (128,32) and (128,224), retaining the radius and bottom line.
This corrects both bounds errors, although validation reported only the first.
The original description remains identical across both geometry replies and
claims interconnected snowy line segments unsupported by their actual shapes.

The rendered PNG shows two separate circles with a large white gap. The
bottom boundary line is not salient in a scaled view; pixel inspection finds
all 512 pixels black on rows 510 and 511, while rows 255 and 256 are white.
The SVG byte replay and canonical Cairo pixel replay match the original.
No first PNG exists for a visual before/after comparison. The model's bounds
correction is observed; useful subject correction remains unestablished.

Six earlier mountain trials were available. The two newest bounded summaries
occupy 2328 of 2400 characters, SHA256
`acd0bad0e70b0a822ec83ac3c3ba0e218793c6488639d00a1a7028ff0841d2a9`.
Both retained trials explicitly reject the mountain subject and have recognition
zero. Their feedback lengths of 259 and 244 characters and observations of
126 and 125 fit intact. The older four trials remain stored but are omitted
from the effective context. Exact delivery to both planning and geometry
requests is checked in the audit. The full current 980-character validation
error/previous-response correction reaches both revision prompts unchanged,
SHA256 `be045f1026010c028fc80460744ac4890dedeea72ca7dfdc48832034113f5ed6`.
There was no first current PNG review to deliver. These checks establish
delivery and a bounds response, without a matched causal memory comparison.

Only attempt 2 has an actual Gemma V3 image report. Both image requests receive
the original PNG; the target request uses the subject-only template without
the blind label or scores. The blind report recognizes vertically stacked
circles and scores 4/4/3 despite the concrete-subject rubric. The target
explicitly rejects a mountain range, with matches_subject=false and normalized
1/0/1. Its claim that one circle rests on the other is contradicted by the
large pixel gap. The literal recognized_subject string `false` remains
unchanged. These are fallible, unauthenticated model judgments.

All six actual artist replies are retained. Only attempt 2 has a textual
critic: satisfied=false with empty changes. The selector chooses the only
rendered attempt 2 and claims it correctly depicts vertical mountain peaks
and interconnected snow-covering lines. The actual primitives, direct pixel
inspection and target image report do not support that claim. The selector
cannot inspect pixels. Its original prose and the run state
`host_reported_not_satisfactory` remain unchanged.

The configured evaluator's first-attempt unavailable reason truthfully says
`No verified PNG available for pixel review`. All six text calls succeeded;
no transport timeout/failure diagnostic path was exercised. No drawing source,
prompt or test changed in this pass. No human evaluation, independent visual
authentication, model-weight update, artistic improvement, retained learning
or generalization is established. No matched frozen/no-memory held-out
controls ran here.

One original SVG/PNG and all 11 exportable original files remain unchanged,
including the first failure, raw replies, image report, selection and receipts.
The gallery adds only the rendered attempt, taking live drafts from 27 to 28;
two scripted fixtures stay separate. The dedicated ART journal reached 79
verified events; its approved private checkpoint passed exact remote/Git-blob,
gzip/base64/hash and temporary SQLite ART-only restore checks. No database,
operational practice record, resource receipt, helper or service log is
exported. Rotation next selects dragon.

Exact command used from the recorded clean execution source:

```bash
BEAN_REASONING_PROVIDER=ollama \
BEAN_OLLAMA_MODEL=qwen2.5:3b \
BEAN_OLLAMA_URL=http://127.0.0.1:11435 \
/workspace/.venv/bin/python /workspace/BEAN-current-draw-source/scripts/run_bean_draw_practice.py \
  --db /workspace/bean-evidence/practice.sqlite3 \
  --out-root /workspace/bean-evidence/live-practice \
  --site /workspace/BEAN-mountains-publish-20261213-1906/docs/bean-draw \
  --vision-model gemma3:4b --backend stdlib \
  --asset-base https://danieloculus0-bot.github.io/BEAN/bean-draw/
```
