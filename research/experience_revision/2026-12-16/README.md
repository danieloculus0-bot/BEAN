# Sustained contradiction (Dec 16): one false label no longer silences a supported rule

Same pre-registered benchmark as [2026-12-04](../2026-12-04/README.md) (`run_drift_benchmark.py`, 30 seeds ×
2 grammars × 3 conditions, restart before the 40-question held-out test). The Dec 4 change made BEAN falsify
retained native rules from host feedback; its own report recorded the known cost: **one corrupted host label made
BEAN abstain on every later question.**

`LocalReasoner(refute_after=k)` now separates two judgments:
* *refuted* (a retained rule stops being applied): ≥ k contradictions among its last 2k−1 applicable labelled outcomes;
* *survives* (may answer in version-space mode or be re-learned): no contradiction among those recent outcomes.

`k = 1` is the Dec 4 rule exactly (reproduced on 180/180 runs). `k = 2` is the new default.

| Held-out, pooled (correct / wrong / abstain) | main before Dec 4 | Dec 4 strict (k=1) | **k = 2 (default)** |
|---|---|---|---|
| one false label | 2400 / 0 / 0 | 0 / 0 / 2400 | **2400 / 0 / 0** |
| drift (world ≠ taught rule) | 67 / 2333 / 0 | 2143 / 0 / 257 | **2224 / 0 / 176** |
| stationary | 2400 / 0 / 0 | 2400 / 0 / 0 | 2400 / 0 / 0 (identical on 60/60 seeds) |

Cost of k = 2: during the drift stream BEAN needs a second contradiction before revising, so stream errors rose
from 60 to 121 (≈ one more per drifting run). The Dec 4 pre-registered criteria still pass (drift wrong ≤ 50% of
baseline, correct ≥ baseline; stationary identical). Raw rows: `refute_after_1.jsonl`, `refute_after_2.jsonl`;
`summary.txt` is the original summarizer's output.
