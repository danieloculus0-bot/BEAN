# Lab037 — does BEAN correct overconfidence on unfamiliar task kinds by use? (exploratory)

**Not pre-registered.** Lab036 froze BEAN after training and found it overconfident on never-trained families.
Lab037 keeps Lab036's training and restart, then runs the never-trained families *online* (choose → act →
record, exploration on), next to a frozen copy of the same trained journal that only predicts. Self-knowledge
syncs every 5 tasks. 10 seeds, 40 tasks per family, scores after the first 10 tasks of each family.
Script: `experiments/self_knowledge/lab037_online_humility.py`; per-seed rows in `seed*.json`; numbers in `summary.json`.

| Family | Brier frozen → online | seeds online better | success frozen → online | asked (online) |
|---|---|---|---|---|
| periodic (Richardson fails) | 0.799 → **0.235** | 10/10 | 0.00 → 0.36 | 32% |
| cad-undeclared | 0.270 → **0.187** | 9/10 | 0.65 → 0.67 | 6% |
| fea (easy) | 0.037 → 0.046 | **4/10 (cost)** | 0.96 → 0.93 | 4% |
| all never-trained | 0.370 → **0.145** | 10/10 | 0.40 → 0.49 | 33% |

**Noticing.** A self-knowledge contradiction opened an Uncertainty Garden question for *periodic* in 10/10
seeds (median: 4.5th task in that family). For *cad-undeclared* it opened in 7/10 seeds (median 15th task).
For *tight-spatial*, where impossible tolerances make asking the right move, it opened in 2/10 seeds.

**Reading.** BEAN's overconfidence on new kinds of task is not permanent: recording outcomes during use
corrects its self-prediction within a handful of tasks, and the contradiction becomes an explicit open question
rather than a silent number. The cost: exploration slightly hurts an already-easy family (fea).
Synthetic tasks, outcomes host-verified against closed-form truth. Thresholds were chosen after looking at one
probe seed, so this is not a ledger-grade claim. A pre-registered rerun would make it one.
