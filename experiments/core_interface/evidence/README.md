# Lab049 — EZ-FEA through BEAN Core Interface v1 (pre-registered)

Criteria: [PREREGISTRATION.md](../PREREGISTRATION.md), committed (e71f8d6) before the adapter or any run.
Seeds 1–10, 80 jobs per session. Adapter: [`integrations/ezfea/bean_core_adapter.py`](../../../integrations/ezfea/bean_core_adapter.py);
runner: `lab049_ezfea.py`; per-seed records in `seed*.json`; values in `result.json`. EZ-FEA @ 544498b.

**What ran.** Every Core was a real `python -m bean.interface serve` process. EZ-FEA (its own app token) asked
BEAN how to mesh each tapered-bar job, ran its actual 1D finite-element solver, checked the tip displacement
against the closed-form solution and told BEAN the result (`source=closed_form_check`). Between sessions the
server was stopped and a new process started on the same Core. A cold Core ran session 2's jobs from scratch.

**Result: all criteria passed.**

| Criterion | Result |
|---|---|
| L1 session-2 value per job, BEAN > cold (≥8/10) | **pass**: 10/10, +3.245 per job (6.007 vs 2.762) |
| L2 continuity across a process restart (10/10) | **pass**: 10/10 — selector digest carried over, every session-1 decision traceable over HTTP from the new process with outcome, source and learning, no duplicates |
| L3 wrong analyses accepted, BEAN ≤ cold (≥8/10) | **pass**: 10/10 (session 2 vs cold, per seed: 2/3, 0/3, 0/4, 0/5, 0/1, 1/2, 1/5, 2/2, 0/3, 1/1) |

Reported: value per job rose from -3.43 (first 20 jobs) to
5.18 (last 20) in session 1. Escalations to an engineer: 28% in
session 1, 10% in session 2, 26% for the cold Core. BEAN's requests
for information (needs) fell from 223 in session 1 to 78 in session 2 (cold: 209).

**What BEAN learned** (seed 1, session 2): coarse mesh for untapered bars, medium for mild tapers, fine for
strong tapers at tight tolerance, and escalation for severe tapers at tight tolerance, where even the 32-element
mesh misses 0.1%. A second application (`claude`) asking about severe/tight jobs in session 2 was told to
escalate in 50/50 cases. In the recorded run that reason read "No method's expected value
beats asking a person"; after the run the reason was changed to cite the evidence (e.g. "the best method,
medium, has estimated success 0.12 from 6 verified outcomes here … below the cost of asking a person").
Decisions and learning were unaffected.

**Limits.** One application and one solver; synthetic job parameters; BEAN chooses among meshes the
application offers and never runs the solver; the closed-form check exists only for this geometry. Same agent.
