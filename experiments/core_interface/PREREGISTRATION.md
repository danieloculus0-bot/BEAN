# Lab049 pre-registration — EZ-FEA through BEAN Core Interface v1: measurable learning and continuity

Committed before the application adapter or experiment script exists, and before any run.

**Application.** EZ-FEA's actual axial-bar finite-element solver (`ezfea.axial_bar.solve`, EZ-FEA @ 544498b)
analyses linearly tapered steel bars. For each job EZ-FEA asks BEAN, over HTTP with its own app token, how
to mesh it: *coarse* (2 elements, cost 0.5), *medium* (8, cost 1), *fine* (32, cost 4), or *ask* (escalate to
an engineer, cost 3). It runs the solver as chosen and an independent **closed-form check** (exact tip
displacement of a linearly tapered bar) decides success: relative error ≤ the job's tolerance. EZ-FEA tells
BEAN the outcome with `source="closed_form_check"`; on escalation the engineer's answer grades all three
meshes in shadow. The situation EZ-FEA reports is the taper class (none < 1.05 ≤ mild < 2 ≤ strong < 8 ≤ severe,
from the end-area ratio) and tolerance class (loose 1%, tight 0.1%). True value per job: +10 correct, −50 wrong
analysis accepted, minus cost; escalation −3 and correct.

**Jobs.** Ratio class drawn none 20% / mild 30% (1.1–2) / strong 30% (2–8) / severe 20% (8–15); tolerance
loose/tight 50/50; length, area, modulus, load drawn per job. 80 jobs per session.

**Arms, per seed.** *BEAN*: session 1 (80 jobs) on a fresh Core server process; the server is stopped; a NEW
server process on the same Core home runs session 2 (80 new jobs). *Cold*: a fresh Core runs only session 2's
jobs. After session 2, a second application (`claude`, own token) asks about 5 severe/tight jobs (reported).
Seeds 1–10.

| ID | Criterion |
|---|---|
| L1 | session 2 mean true value per job: BEAN > cold in ≥ 8/10 seeds |
| L2 | continuity in 10/10 seeds: session-2 server starts with the selector digest session 1 ended with; every session-1 decision id is retrievable in session 2 over HTTP with its outcome, source and learning; no decision recorded twice |
| L3 | wrong analyses accepted in session 2: BEAN ≤ cold in ≥ 8/10 seeds |

Reported without thresholds: session-1 learning curve (first vs last 20 jobs), escalation rate, BEAN's
requests (needs / investigations), and what `claude` was told. Any failure is the result.
