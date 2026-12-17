# Lab048 pre-registration — vigilance that fades when changes stop

Committed before implementation or any run. Lab047's limitation: once BEAN had concluded 3 times that a
situation changed, it stayed vigilant forever. Change under test (`SelfKnowledge(..., pattern_window=6)`):

* BEAN records a **stable experience** once per (method, family) when it has ≥ 30 outcomes there, the 90% lower
  bound of success is ≥ 0.5, no change has been concluded for it and the change test finds none.
* Experiences (each concluded change, each stable experience) are kept in order. BEAN is vigilant only while
  it has concluded ≥ 3 changes in total **and** at least 2 of its last 6 experiences were changes.
  `pattern_window=None` reproduces Lab047 (never fades).

World as Lab047 (each family its own quick tool; 60 trials; change trial uniform in 20–35), with **12
families**: families 1–3 always change. **Settled world:** families 4–12 stay at 0.85. **Change world:**
families 4–12 also change. Arms: **none** (no patterns), **persistent** (`pattern_window=None`), **fading**
(`pattern_window=6`); all self-correct. Seeds **41–60** (never run).

| ID | Criterion |
|---|---|
| S1 | settled world: fading arm not vigilant at the end in ≥ 18/20 seeds (persistent is reported) |
| S2 | change world: fading arm still vigilant at the end in ≥ 18/20 seeds, and its reward in the 15 trials after each change (families 4–12) beats **none** in ≥ 15/20 seeds |
| S3 | settled world: surprise-triggered checks in families 9–12, fading < persistent on the mean |

Reported: reward differences between arms in the settled world. Any failure is the result.
