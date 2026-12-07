# Original recognition-repair drawing run

These are the unchanged drawings and receipts from **2026-11-24 17:23:40–17:33:56 UTC** on Contabo. The existing BEAN SketchLab used **qwen2.5:7b** to choose its composition and every geometric primitive, with **gemma3:4b** reviewing the actual PNGs. A human fixed the subject to **“A Sunset Over a Quiet Beach,”** reusing the earlier pilot's model-chosen subject. This run's subject was therefore **human supplied**, not a new autonomous choice.

**The preserved drawing pipeline and artifact integrity are verified. A recognizable sunset, successful repair and learning improvement are not established.** This archive was recovered and audited on December 7; no drawing or model response was generated during recovery.

View the originals: **[attempt 1 PNG](original/artifacts/attempt_01.png)** / [SVG](original/artifacts/attempt_01.svg) / [receipt](original/artifacts/attempt_01.json); **[attempt 2 PNG](original/artifacts/attempt_02.png)** / [SVG](original/artifacts/attempt_02.svg) / [receipt](original/artifacts/attempt_02.json). The [third attempt](original/artifacts/attempt_03.json) failed canvas bounds validation before SVG/PNG output; its [raw model response](original/artifacts/attempt_03.raw.json) is retained.

The artist selected **attempt 2**. The final run state remains **`attempt_failed_ValueError`**, reflecting the failed third attempt. Worker exit status 0 in [systemd-status.txt](original/systemd-status.txt) does not erase that failure. [Complete run receipt](original/artifacts/run.json), [all nine artist calls](original/artifacts/model_calls.json), [original stdout](original/repair.stdout.json), [original stderr warning](original/repair.stderr.log).

## Provenance and preserved disagreements

- Executed source: **`e2249f55d951ac1eea352c40621618ada33ad370`**. All four recorded runtime module hashes match that exact Git commit.
- Run ID: `3a81dc17-074c-4dc1-b89a-c557f56ec362`; task: `contabo-recognition-repair-20261124`; seed: `202611241`.
- Artist: `qwen2.5:7b`, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`.
- Image reviewer: `gemma3:4b`, digest `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`. [Provider receipt](original/provider.json) records Ollama `0.40.18`. Model blobs were not downloaded or independently rehashed during recovery.

Gemma's title-blind review described attempt 1 as a lever/pulley diagram and attempt 2 as a projectile diagram. Its target-aware prose explicitly said that neither depicts a sunset or beach, yet its normalized subject-recognition score was **4/4** and `satisfactory=true` for both. The recorded coherence / recognition / composition scores were **4 / 4 / 3** and **3 / 4 / 3**. These contradictory original reports remain unchanged: [attempt 1 image review](original/artifacts/attempt_01.vision.json), [attempt 2 image review](original/artifacts/attempt_02.vision.json).

The artist's own coordinate-based critiques said both drawings failed to represent the requested scene and recorded `satisfied=false`. Its final selection reason nevertheless claimed that the target-aware review recognized a sunset. That reason conflicts with the retained review text. Neither the original positive status nor the final selection is evidence of successful subject recognition.

The [separate host visual review](audit/host-visual-review.json) was written only after both original PNGs were displayed during recovery. The observer saw detached circles, crossing diagonals, a lower horizontal line and a rectangle; neither image reliably depicted the requested beach/sunset. This was an unblinded host-model observation, not a human aesthetic evaluation, and it was not fed back to the artist.

Attempt 3 placed a circle at `(224, 256)` with radius `12`, extending to y=268 on the 0..256 canvas. Local replay reproduced its **exact original ValueError**. No replacement image was created and no geometry was repaired.

## Replay and retained drawing memory

The [artifact audit](audit/artifact-integrity.json) verified all **20 original export hashes**, plus exact-byte copies of those files and `export-hashes.json`. The two raw drawing responses reproduce their original SVG bytes exactly. Pinned-source safe rasterization reproduces both exported PNGs **pixel-for-pixel in RGB**. Sidecar, raw-response, model-call and linked image-review hashes agree.

This run used `memory_mode=adaptive` and retained two summarized drawing records from the [earlier pilot](../vps-pilot-2026-11-24/README.md). The exact retained context and hash occur in all three geometric drawing prompts. Both later planning prompts and geometric prompts contain the preceding attempt's actual-image feedback and PNG hash. This verifies **delivery of prior evidence**, not useful application or learning.

The [bounded original drawing journal](original/drawing-journal.sqlite3.gz) contains exactly **seven drawing events**: the pilot's two drafts and completion, followed by this run's three drafts and completion. The [independent journal audit](audit/journal-local-audit.json) verified the complete SHA chain, canonical payload bytes and every exact sidecar/run payload. Its first three rows match the already-public pilot journal exactly; rebuilding context from those pilot drafts matches this run's retained context and SHA. It contains no primary Core database or unrelated live history. SQLite integrity is `ok`, and there are no freelist pages.

No model weights changed. This is one same-subject revision run without matched learning controls or held-out evaluation. Changed drawings, memory delivery and successful frozen replay do not demonstrate learning gain.

## Recovery and reproduction

The source Actions artifact was `bean-contabo-recognition-repair` (artifact `14946488938`, run `45447765894`). Its downloaded **67,278-byte ZIP** matched SHA-256 `569961470e06d502812e574a576ecdd243cbccac51ee7e720c05f9e651d85f42`. Both ZIP and nested tar were bounded and checked for absolute/traversal paths, links and special files before extraction. The later duplicate workflow `45448371651` failed because the export directory already existed; it did not create additional artwork.

Only the reviewed generic drawing export is copied under [original/](original/). Download archives, signed URLs, credentials, host configuration, private Actions logs and unrelated history are excluded. Original absolute drawing paths in receipts are provenance; use the relative links above. The source/copy hashes are in [source-copy-manifest.json](source-copy-manifest.json). [Artifact review](artifact-public-review.json) binds the exact drawing files; [full review](public-review.json) and its [detached digest](public-review.sha256) bind this archive. These are content-review records, not independent authentication of provider identity or human approval of artistic quality.

The read-only verifiers require the pinned Git commit, Pillow and CairoSVG. From the repository root:

```sh
python docs/bean-draw/runs/recognition-repair-2026-11-24/audit/audit_recognition_export.py \
  --repo . --original docs/bean-draw/runs/recognition-repair-2026-11-24/original \
  --report /tmp/recognition-artifact-audit.json
python docs/bean-draw/runs/recognition-repair-2026-11-24/audit/audit_journal.py \
  --repo . --original docs/bean-draw/runs/recognition-repair-2026-11-24/original \
  --report /tmp/recognition-journal-audit.json
```

Both verifiers use temporary replay files, leave the originals unchanged and make no model or server call. The journal comparison also requires the retained earlier pilot archive.
