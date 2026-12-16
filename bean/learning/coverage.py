"""Where each part of BEAN's learning stands relative to the universal experience cycle.

Kept in code so a test can hold every row to the repository: each path must
exist, and a row marked ``integrated`` must actually be imported by the module
it names. ``disconnected`` and ``research_only`` rows say what is missing; they
are not hidden.
"""
from __future__ import annotations

INTEGRATED, ADAPTER, PARTIAL, DISCONNECTED, RESEARCH = (
    "integrated", "integrated (adapter)", "partial", "disconnected", "research_only")

# (component, path, cycle step, status, wired through, note)
MATRIX = (
    ("SpongeTD Q-learner", "bean/optimization/sponge_td.py", "predict / select / learn", INTEGRATED,
     "bean/learning/runtime.py", "the cycle's only policy; scored checkpoints are the restart path"),
    ("LearningRuntime", "bean/learning/runtime.py", "select / feedback / checkpoint", INTEGRATED,
     "bean/learning/experience_cycle.py", "lesson space, not domain, keys the policy so lessons can be shared"),
    ("ExperienceBank journal", "bean/learning/experimental.py", "retain (episodes, transfers, exchanges)", INTEGRATED,
     "bean/learning/experience_cycle.py", "SHA-chained; successes and failures both recorded"),
    ("Transfer gate", "bean/learning/transfer_gate.py", "transfer: probe selection", INTEGRATED,
     "bean/learning/experience_cycle.py", "lesson vs safe default on paired probes"),
    ("Held-out transfer audit", "bean/learning/transfer_holdout.py", "measure on independent holdouts", INTEGRATED,
     "bean/learning/experience_cycle.py", "frozen, no-memory, grammar-matched and strong controls"),
    ("Contradiction Court", "bean/cognition/contradiction_court.py", "challenge / revise", INTEGRATED,
     "bean/learning/experience_cycle.py", "failed transfers and AXIOM rollbacks become open conflicts"),
    ("Experience ledger (hypotheses)", "bean/learning/experiential_judgment.py", "retain / recall (AXIOM QCDSM)", ADAPTER,
     "bean/integration/axiom_experience.py", "used by the AXIOM loop; the cycle does not read it yet"),
    ("Challenge gate", "bean/cognition/challenge_gate.py", "challenge dependents", PARTIAL,
     "bean/learning/experiential_judgment.py", "blocks AXIOM adjustments on contested evidence; the cycle refuses "
     "families through transfer receipts instead"),
    ("Tool registry and portfolio", "bean/runtime/ecosystem_tools.py", "select tool / perform", INTEGRATED,
     "bean/evaluation/multi_tool_workflow_lab.py", "EZ-CAD, EZ-CAM, EZ-FEA, EZstimate, EZ-FAIR (CLI transport) and "
     "PM Tracker live through manifests when their checkouts are present; EZ-PPAP and EZ-Office have no callable "
     "manifest and are listed as disconnected with the reason"),
    ("Drawing review", "bean/integration/drawing_review.py", "observe: independent check of extracted requirements",
     INTEGRATED, "bean/integration/manufacturing_package.py", "pypdf text pass vs EZ-FAIR candidates; note grammars "
     "are human-written (ABSTRACTIONS)"),
    ("Engineering RFI", "bean/integration/engineering_rfi.py", "act: request clarification", INTEGRATED,
     "bean/integration/manufacturing_package.py", "traceable RFIs, controlled letterhead, LLM draft rejected if it "
     "adds values; filed as AXIOM proposals"),
    ("Maintenance constraints", "bean/integration/maintenance_constraints.py", "observe: equipment condition",
     INTEGRATED, "bean/integration/manufacturing_package.py", "PM Tracker evidence classes gate routing; losses "
     "counted once"),
    ("Manufacturing package workflow", "bean/integration/manufacturing_package.py", "multi-tool workflow", PARTIAL,
     "bean/tests/test_mounting_plate_acceptance_cross_repo.py", "mounting plate A/B acceptance; CAM toolpaths, "
     "FAIR form, PPAP, shipping and PDM are manual or unavailable"),
    ("State refinement", "bean/learning/state_refinement.py", "contradiction recognition / strategy refinement",
     RESEARCH, None, "candidate state features from BEAN's own receipts, selected by experience, certified on fresh "
     "tasks with a paired bound against the best constant action; see docs/STATE_DISCOVERY_LAB.md"),
    ("Multi-tool workflow lab", "bean/evaluation/multi_tool_workflow_lab.py", "transfer into unfamiliar workflows",
     RESEARCH, None, "synthetic drawings through real EZ-FAIR and EZ-CAD; see docs/MULTI_TOOL_WORKFLOW_LAB.md"),
    ("Estimation tools", "bean/runtime/estimation_tools.py", "perform + independent reference", INTEGRATED,
     "bean/evaluation/universal_transfer_lab.py", "estimates and closed-form truths are separate functions"),
    ("AXIOM lesson exchange", "bean/integration/axiom_experience.py", "two-way exchange with human review", INTEGRATED,
     "bean/integration/axiom_experience.py", "proposals only; approvals and rollbacks flow back as receipts"),
    ("Strategy selection", "bean/learning/strategy_selection.py", "select among measured arms", PARTIAL,
     "bean/learning/experimental.py", "shares the ExperienceBank journal; not called by the cycle"),
    ("Native reasoning skills", "bean/learning/native_skills.py", "reasoning", DISCONNECTED,
     None, "no verified-outcome feedback into the cycle yet"),
    ("Drawing benchmark", "bean/creativity/drawing_benchmark.py", "drawing practice", DISCONNECTED,
     None, "has its own frozen protocol; not yet expressed as cycle tasks"),
    ("Stdlib neural learning service", "bean/neural/service.py", "learn / consolidate / promote / verify",
     PARTIAL, "bean_run.py", "opt-in via BEAN_NEURAL_DB: NeuralQ and learned recall with exactly-once credit, "
     "provisional/consolidated/verified states, full-store promotion and live Q A/B; the cycle does not call it "
     "directly; Lab033 uses NeuralQ as one selectable method"),
    ("Method selector", "bean/learning/method_selection.py", "predict / select method / revise", RESEARCH,
     None, "predicts success and utility of each method (SpongeTD lesson, NeuralQ, deterministic tools, ask) "
     "before acting; journal-backed; Contradiction Court on broken trust; see Lab033"),
    ("Self-knowledge", "bean/cognition/self_knowledge.py", "retain / recall / challenge (about itself)", INTEGRATED,
     "bean_run.py", "reads every learning journal read-only (chain-verified) and keeps evidence-levelled self.* claims, "
     "Brain 0.13 hypotheses and event-spine events in step; Lab036 measured its calibration"),
    ("Persistent research ledger", "research/learning_ledger.jsonl", "research history", RESEARCH,
     None, "the anticipatory persistent_ledger lives on experiment branches; its scoreboard itself says "
     "repeatability only, not independent learning progress"),
)


def matrix() -> list[dict]:
    keys = ("component", "path", "cycle_step", "status", "wired_through", "note")
    return [dict(zip(keys, row)) for row in MATRIX]
