"""Universal transfer lab: learn *when a cheap estimate can be trusted* once, use it across domains.

Lesson space ``estimate-trust``. Every task asks for a quantity within a
relative tolerance. BEAN may answer with a cheap coarse estimate or pay for a
fine one. Before choosing, it takes two cheap estimates at resolutions n and
n/2; the abstract state is how far apart they are relative to the tolerance:

    state = clamp(round(log2(gap / tolerance)), -4, 4), gap = |e(n) - e(n/2)| / |e(n)|

That mapping is hand-written per family (the shared abstraction); BEAN learns
the policy over it from outcomes checked against independent exact references.

Families (all synthetic, seeded):
  spatial   (source)          drawn-curve length by an n-segment polyline vs closed-form arc length
  math      (target)          smooth integrals, midpoint rule          vs closed form
  fea       (target, EZ-FEA)  tapered-bar tip displacement, real EZ-FEA solver via its manifest
                                                                       vs closed form
  periodic  (negative control) integrands whose coarse samples alias: two cheap estimates agree
                               and are both wrong, so "agreement => trust" should fail to transfer
"""
from __future__ import annotations

import math
import random

from bean.runtime.estimation_tools import curve_length_exact, integral_exact

SPACE = "estimate-trust"
ACTIONS = ("coarse", "fine")
TOLERANCES = (0.002, 0.005, 0.01, 0.02, 0.05)
FINE_COST = 6.0
PROBE_COST = 1.0


def bucket(e_n, e_half, tol):
    gap = abs(e_n - e_half) / max(abs(e_n), 1e-12)
    if gap == 0:
        return -4
    return max(-4, min(4, round(math.log2(gap / tol))))


class _Task:
    tool = None
    coarse_n = 16
    fine_n = 256

    def __init__(self, task_id, tol):
        self.task_id, self.tol = task_id, tol

    def _estimate(self, registry, n):
        raise NotImplementedError

    def observe(self, registry):
        e_n, e_half = self._estimate(registry, self.coarse_n), self._estimate(registry, self.coarse_n // 2)
        self._coarse = e_n
        return {"state": [bucket(e_n, e_half, self.tol)], "cost": PROBE_COST}

    def act(self, registry, action):
        if action == "coarse":
            return {"answer": self._coarse, "cost": 0.0, "tool": f"{self.tool}@{self.coarse_n}"}
        return {"answer": self._estimate(registry, self.fine_n), "cost": FINE_COST, "tool": f"{self.tool}@{self.fine_n}"}

    def verify(self, answer):
        truth = self.truth()
        error = abs(answer - truth) / abs(truth)
        return {"correct": error <= self.tol, "error": round(error, 8), "verified_by": self.reference}


class CurveLength(_Task):
    domain, family, tool, reference = "spatial", "spatial", "spatial.polyline_length", "closed-form arc length"
    coarse_n, fine_n = 8, 256

    def __init__(self, task_id, curve, tol):
        super().__init__(task_id, tol)
        self.curve = curve

    def _estimate(self, registry, n):
        return registry.call(self.tool, {"curve": self.curve, "n": n})["estimate"]

    def truth(self):
        return curve_length_exact(self.curve)


class Integral(_Task):
    domain, family, tool, reference = "math", "math", "math.midpoint_integral", "closed-form antiderivative"
    coarse_n, fine_n = 8, 512

    def __init__(self, task_id, integrand, tol, family="math"):
        super().__init__(task_id, tol)
        self.integrand, self.family = integrand, family

    def _estimate(self, registry, n):
        return registry.call(self.tool, {"integrand": self.integrand, "a": 0.0, "b": 1.0, "n": n})["estimate"]

    def truth(self):
        return integral_exact(self.integrand, 0.0, 1.0)


class TaperedBar(_Task):
    domain, family, tool, reference = "engineering", "fea", "ez-fea.axial_bar_solve", "closed-form tapered-bar extension"
    coarse_n, fine_n = 4, 64
    L, E, A0, F = 1.0, 2.0e11, 4.0e-4, 5.0e4

    def __init__(self, task_id, taper, tol):
        super().__init__(task_id, tol)
        self.taper = taper  # area falls linearly from A0 to A0 * (1 - taper)

    def _estimate(self, registry, n):
        h = self.L / n
        elements = [{"length_m": h, "area_m2": self.A0 * (1 - self.taper * (i + .5) / n), "youngs_modulus_pa": self.E}
                    for i in range(n)]
        forces = [0.0] * n + [self.F]
        result = registry.call(self.tool, {"model": {"elements": elements, "nodal_forces_n": forces,
                                                     "prescribed_displacements_m": {"0": 0.0}}})
        return result["displacements_m"][-1]

    def truth(self):
        c = self.taper
        return self.F * self.L / (self.E * self.A0 * c) * math.log(1 / (1 - c))


def _curve(rng):
    kind = rng.choice(("parabola", "catenary", "spiral"))
    if kind == "parabola":
        params = {"a": rng.uniform(0.2, 3.0), "b": rng.uniform(0.5, 3.0)}
    elif kind == "catenary":
        params = {"b": rng.uniform(0.5, 4.0), "c": rng.uniform(0.4, 2.0)}
    else:
        params = {"k": rng.uniform(0.05, 0.4), "T": rng.uniform(math.pi, 4 * math.pi)}
    return {"kind": kind, "params": params}


def spatial_tasks(seed, n, prefix="S"):
    rng = random.Random(f"spatial:{seed}")
    return [CurveLength(f"{prefix}{seed}-{i}", _curve(rng), rng.choice(TOLERANCES)) for i in range(n)]


def math_tasks(seed, n, prefix="M"):
    rng = random.Random(f"math:{seed}")
    out = []
    for i in range(n):
        kind = rng.choice(("poly", "exp", "bump"))
        if kind == "poly":
            params = {f"c{j}": rng.uniform(-3, 3) for j in range(4)}
            params["c0"] = abs(params["c0"]) + 4  # keep the integral away from zero
        elif kind == "exp":
            params = {"k": rng.choice((-1, 1)) * rng.uniform(0.5, 4)}
        else:
            params = {"k": rng.uniform(5, 400), "m": rng.uniform(0.2, 0.8)}
        out.append(Integral(f"{prefix}{seed}-{i}", {"kind": kind, "params": params}, rng.choice(TOLERANCES)))
    return out


def fea_tasks(seed, n, prefix="F"):
    rng = random.Random(f"fea:{seed}")
    return [TaperedBar(f"{prefix}{seed}-{i}", rng.uniform(0.15, 0.9), rng.choice(TOLERANCES)) for i in range(n)]


def periodic_tasks(seed, n, prefix="P"):
    """Negative control: 1 + cos(2 pi k x) with k a multiple of 16 aliases to 2 at n = 8 and n = 4 (truth 1)."""
    rng = random.Random(f"periodic:{seed}")
    return [Integral(f"{prefix}{seed}-{i}", {"kind": "periodic", "params": {"k": float(16 * rng.randint(1, 6))}},
                     rng.choice(TOLERANCES), family="periodic") for i in range(n)]


# --- the reproducible experiment -------------------------------------------------
def build_registry():
    """BEAN's toolbox for this lab: estimation tools plus every portfolio program BEAN can reach."""
    from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools
    from bean.runtime.estimation_tools import register_estimation_tools
    registry = ToolRegistry()
    register_estimation_tools(registry)
    coverage = register_ecosystem_tools(registry)
    return registry, coverage


def _mean(xs):
    return round(sum(xs) / len(xs), 4) if xs else None


def _evaluate(cycle, tasks, policy, honor_transfer=False, snapshot=None):
    rows = [cycle.run(t, learn=False, record=False, policy=policy, honor_transfer=honor_transfer, snapshot=snapshot)
            for t in tasks]
    return {"mean_reward": _mean([r["reward"] for r in rows]),
            "accuracy": _mean([1.0 if r["outcome"]["correct"] else 0.0 for r in rows]),
            "fine_rate": _mean([1.0 if r["action"] == "fine" else 0.0 for r in rows])}


def run_experiment(workdir, *, seed=7, train=240, holdout=40, probes=12):
    """Run the whole lifecycle once; every number in the result is measured, nothing is asserted in advance."""
    from pathlib import Path
    from bean.learning.experience_cycle import ExperienceCycle
    from bean.memory.store import init_store

    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    init_store(str(work / "bean.sqlite"))
    registry, coverage = build_registry()
    if "ez-fea.axial_bar_solve" not in registry.tools:
        raise RuntimeError("EZ-FEA is not importable; put the EZ-FEA checkout on PYTHONPATH")

    def open_cycle():
        return ExperienceCycle(space=SPACE, actions=ACTIONS, policy_path=str(work / "policy.sqlite"),
                               bank_path=str(work / "experience.sqlite"), registry=registry, safe_action="fine")

    cycle = open_cycle()
    # 1. Acquire the lesson in the source domain from verified outcomes.
    curve, rewards = [], []
    cycle.snapshot("before_lesson")  # the "frozen" control: the same learner before it learned anything here
    for i, task in enumerate(spatial_tasks(seed, train, prefix="Strain")):
        rewards.append(cycle.run(task, learn=True)["reward"])
        if i + 1 == 20:
            cycle.snapshot("after_20")
        if (i + 1) % 40 == 0:
            curve.append(_mean(rewards[-40:]))

    # 2. Unseen source tasks: does the learned policy beat its controls where it was learned?
    source_holdout = spatial_tasks(seed + 1000, holdout, prefix="Shold")
    source = {name: _evaluate(cycle, source_holdout, name) for name in ("experienced", "no_memory", "strong")}
    source["after_20_episodes"] = _evaluate(cycle, source_holdout, "frozen", snapshot="after_20")

    # 3. File the policy only after it is scored against no memory on 30+ unseen tasks.
    checkpoint = cycle.checkpoint(spatial_tasks(seed + 2000, 40, prefix="Sval"))

    # 4. Transfer: probes select, disjoint held-out tasks certify, failures go to the Contradiction Court.
    families = {"math": math_tasks, "fea": fea_tasks, "periodic": periodic_tasks}
    transfers = {}
    for family, make in families.items():
        tasks = make(seed, probes + holdout, prefix=f"{family[:1].upper()}x")
        result = cycle.transfer(family, probes=tasks[:probes], holdouts=tasks[probes:], frozen_snapshot="before_lesson")
        transfers[family] = {k: result[k] for k in ("decision", "reason", "probe_advantage", "holdout_means",
                                                    "conflict_id", "selection_sha256", "audit_sha256")}
    q_before = {k: list(v) for k, v in cycle.runtime.policy.q.items()}
    cycle.close()

    # 5. Restart: a fresh process view of the same files must behave identically.
    cycle = open_cycle()
    restored = cycle.runtime.policy.q == q_before
    after = {}
    for family, make in (("spatial", spatial_tasks), *families.items()):
        unseen = make(seed + 3000, holdout, prefix=f"{family[:1].upper()}new")
        after[family] = {
            # what BEAN does now, honoring its own transfer decisions
            "with_lessons": _evaluate(cycle, unseen, "experienced", honor_transfer=True),
            # what it would do if it ignored them (the counterfactual the decision protects against)
            "ignoring_transfer_decisions": _evaluate(cycle, unseen, "experienced", honor_transfer=False),
            "no_memory": _evaluate(cycle, unseen, "no_memory"),
            "safe_default": _evaluate(cycle, unseen, "strong"),
        }
    # One recorded episode per family after restart, so the journal shows the refusal being applied.
    witnesses = {family: cycle.run(make(seed + 4000, 1, prefix="W")[0], learn=False)
                 for family, make in (("spatial", spatial_tasks), *families.items())}
    contradictions = cycle.open_contradictions()
    journal = cycle.bank.journal.events()  # replays and verifies the whole SHA chain; raises if tampered
    receipts = {kind: len(cycle.bank.events_of(kind)) for kind in ("episode", "transfer")}
    cycle.close()

    return {
        "schema": "bean.universal_transfer_lab.v1", "seed": seed, "space": SPACE,
        "toolbox": coverage,
        "source_learning_curve": curve,
        "source_holdout": source,
        "checkpoint": {k: checkpoint.get(k) for k in ("checkpoint_saved", "score", "delta", "sample_count", "promotable", "memory_sha256")},
        "transfer": transfers,
        "restart": {"policy_restored_exactly": restored, "after_restart": after,
                    "witness_actions": {f: {"action": w["action"], "why": w["why"], "correct": w["outcome"]["correct"]}
                                        for f, w in witnesses.items()},
                    "journal_verified": True, "journal_events": len(journal), "receipts": receipts},
        "open_contradictions": [{"against": c["claim_b_key"], "summary": c["summary"]} for c in contradictions],
    }


def main(argv=None):
    import argparse
    import json
    import tempfile
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workdir")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    result = run_experiment(args.workdir or tempfile.mkdtemp(prefix="bean-transfer-"), seed=args.seed)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        open(args.out, "w").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
