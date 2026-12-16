"""Strict transfer audit: best-constant controls and a paired lower bound.

Reproduces, with synthetic rewards, the two ways the legacy audit certified
noise (docs/STATE_DISCOVERY_LAB.md; Lab034).
"""
import random

from bean.learning.transfer_gate import evaluate_transfer
from bean.learning.transfer_holdout import audit_transfer

CONTROLS = {c: c for c in ("frozen", "no_memory", "grammar_matched", "strong")}


def _selection(reward):
    sel = evaluate_transfer(retained="lesson", alternative="strong",
                            probe_ids=[f"p{i}" for i in range(8)], reward=reward)
    assert sel["selected"] == "lesson"
    return sel


def test_uncovered_constant_action_defeats_legacy_but_not_strict():
    # Two actions; untrained default and safe default are the SAME action (A).
    # The "lesson" is just "always B", which is better than A but no better than B.
    def reward(name, task):
        if name in ("lesson", "always:B"):
            return 1.0
        return 0.0  # frozen / no_memory / grammar_matched / strong / always:A all take A

    sel = _selection(reward)
    held = [f"h{i}" for i in range(40)]
    legacy = audit_transfer(selection=sel, holdout_ids=held, reward=reward, controls=CONTROLS)
    assert legacy["passed"]  # the historical false certification
    strict = audit_transfer(selection=sel, holdout_ids=held, reward=reward, controls=CONTROLS,
                            constants={"always:A": "always:A", "always:B": "always:B"},
                            require_bound=True)
    assert not strict["passed"] and strict["advantages"]["always:B"] == 0


def test_positive_mean_from_noise_fails_the_bound():
    rng = random.Random(11)
    noise = {(n, t): rng.gauss(0, 1) for n in ("lesson", *CONTROLS) for t in [f"h{i}" for i in range(40)]}

    def reward(name, task):
        if task.startswith("p"):
            return 1.0 if name == "lesson" else 0.0
        base = noise[(name, task)]
        return base + (0.15 if name == "lesson" else 0.0)  # tiny true edge, large noise

    sel = _selection(reward)
    held = [f"h{i}" for i in range(40)]
    strict = audit_transfer(selection=sel, holdout_ids=held, reward=reward, controls=CONTROLS,
                            require_bound=True)
    assert not strict["passed"]
    assert any(v <= 0 for v in strict["lower_95_bounds"].values())


def test_strict_needs_thirty_holdouts():
    def reward(name, task):
        return 1.0 if name == "lesson" else 0.0

    sel = _selection(reward)
    small = audit_transfer(selection=sel, holdout_ids=[f"h{i}" for i in range(10)], reward=reward,
                           controls=CONTROLS, require_bound=True)
    assert not small["passed"] and small["bound_note"].startswith("insufficient_holdouts")
    # A genuine, consistent advantage passes with enough held-out tasks.
    big = audit_transfer(selection=sel, holdout_ids=[f"h{i}" for i in range(40)], reward=lambda n, t:
                         (1.0 if n == "lesson" else 0.0) + 0.01 * (int(t[1:]) % 3),
                         controls=CONTROLS, require_bound=True)
    assert big["passed"]


def test_lesson_tied_with_a_constant_is_used_but_labelled_a_default():
    """Multi-tool lab, Pass III: a lesson that ties "always proceed" yet beats every named control
    (the safe default included) is not a learned distinction, but refusing it would force the
    safe default (-23 vs +9.5). ExperienceCycle labels it accepted_constant instead."""
    from bean.learning.experience_cycle import ExperienceCycle

    def reward(name, task):
        if name in ("lesson", "always:proceed"):
            return 9.5 + 0.01 * (int(task[1:]) % 3)
        return -23.0 + 0.01 * (int(task[1:]) % 5)  # every named control behaves like the safe default

    sel = _selection(reward)
    audit = audit_transfer(selection=sel, holdout_ids=[f"h{i}" for i in range(40)], reward=reward,
                           controls=CONTROLS, constants={"always:proceed": "always:proceed",
                                                         "always:clarify": "always:clarify"},
                           require_bound=True)
    assert not audit["passed"]
    assert ExperienceCycle._constant_equivalent(audit)
    # ...but not when a constant is demonstrably better than the lesson.
    worse = dict(audit, upper_95_bounds=dict(audit["upper_95_bounds"], **{"always:proceed": -0.5}))
    assert not ExperienceCycle._constant_equivalent(worse)
