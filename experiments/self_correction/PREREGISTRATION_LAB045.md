# Lab045 pre-registration — a checker that is wrong only some of the time

Committed before the script change or any run. Lab044's weak point: a source that is only sometimes wrong may
escape diagnosis, or have a generalised distrust lifted too early. Same world as Lab044 (four families,
100 trials each, shadow grading, *fast* 0.9, *careful* 0.95), except *checker* reports **failure for half of
true successes** (chosen at random per report) in all four families, otherwise the truth.
Arms: **plain** (no self-correction) and **full** (self-correction + generalisation). Seeds 1–20.

| ID | Criterion |
|---|---|
| Q1 | no harm: mean true reward over all 400 trials, full − plain ≥ −0.5 per trial |
| Q2 | improvement: full > plain over all 400 trials in ≥ 14/20 seeds |

Reported: seeds where the checker was distrusted (anywhere / everywhere), and seeds where a family-4 lift occurred.
Any failure is the result.
