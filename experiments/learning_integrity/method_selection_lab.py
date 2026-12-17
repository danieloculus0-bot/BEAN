"""Lab033: BEAN selects its own methods across tools and domains, restarts, and transfers.

The complete multi-tool cycle the review asked for, on synthetic problems with
independent closed-form references:

 1. encounter a problem              (curve length, integral, CAD part volume, ...)
 2. recall prior experience          (MethodSelector record, ExperienceCycle Q-values)
 3. select / combine tools           coarse | fine | richardson (two tool calls combined)
                                     | SpongeTD lesson | NeuralQ lesson | ask
 4. predict the outcome              P(success), uncertainty, expected utility per method
 5. execute                          BEAN estimation tools, EZ-CAD kernel, EZ-FEA solver
 6. independent evaluation           closed-form truth, never the estimator itself
 7. revise                           posterior update; Contradiction Court on broken trust
 8. retain                           SHA-chained journals
 9. restart                          everything reloaded from disk; digests compared
10. unseen problems                  new seeds of the training families
11. transfer                         families never trained on: EZ-FEA tapered bars, CAD parts
                                     with undeclared holes, aliasing integrals, impossible tolerance

Real portfolio tools: EZ-CAD ``inspect`` (axiom-capability/1, branch
claude/capability-contract) and EZ-FEA ``axial_bar_solve`` (branch
claude/capability-manifest) when importable; families whose tool is missing
are reported as unavailable, never simulated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import sys
import tempfile
from pathlib import Path

from bean.evaluation import universal_transfer_lab as lab
from bean.learning.experience_cycle import ExperienceCycle
from bean.learning.method_selection import ASK, MethodSelector
from bean.memory.store import get_store, init_store
from bean.neural.q_network import NeuralQ
from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools
from bean.runtime.estimation_tools import register_estimation_tools

SCHEMA = "bean.lab033.method_selection.v1"
CORRECT, WRONG = 10.0, -20.0
METHODS = ("coarse", "fine", "richardson", "tabular_lesson", "neural_lesson", ASK)
FIXED = ("coarse", "fine", "richardson", "tabular_lesson", "neural_lesson", ASK)
IN3 = 16387.064


# ------------------------------------------------------------------ CAD family
class CadVolume:
    """Part volume: BEAN polygon estimate (cheap) vs EZ-CAD kernel (exact, costly).

    ``undeclared`` parts have extra holes that exist in the CAD model but not in
    the declared feature list the cheap estimate uses (cf. Pass II's
    mfg-undeclared family), so cheap estimates agree with each other and are wrong.
    """
    domain, reference, tool = "manufacturing", "closed-form prismatic volume", "ez-cad.inspect"
    coarse_n = 8

    def __init__(self, task_id, family, spec, tol):
        self.task_id, self.family, self.spec, self.tol = task_id, family, spec, tol

    def _poly(self, r, n):
        return 0.5 * n * r * r * math.sin(2 * math.pi / n)

    def _estimate(self, registry, n):
        s = self.spec
        base = s["L"] * s["W"] if s["kind"] == "plate" else self._poly(s["D"] / 2, n)
        cut = sum(c * self._poly(d / 2, n) for c, d in s["declared"])
        return (base - cut) * s["T"] * IN3

    def observe(self, registry):
        self.e_n, self.e_half = self._estimate(registry, self.coarse_n), self._estimate(registry, self.coarse_n // 2)
        return {"state": [lab.bucket(self.e_n, self.e_half, self.tol)], "cost": lab.PROBE_COST}

    def _model(self):
        s, mm = self.spec, 25.4
        if s["kind"] == "plate":
            outline = {"id": "o", "type": "sketch", "kind": "rectangle", "plane": "XY", "x": 0, "y": 0,
                       "w": s["L"] * mm, "h": s["W"] * mm}
            span = s["L"]
        else:
            outline = {"id": "o", "type": "sketch", "kind": "circle", "plane": "XY", "x": 0, "y": 0,
                       "r": s["D"] * mm / 2}
            span = s["D"] * 0.7
        feats = [outline, {"id": "body", "type": "extrude", "sketch": "o", "distance": s["T"] * mm}]
        holes = [d for c, d in s["actual"] for _ in range(c)]
        for i, d in enumerate(holes):
            x = (i - (len(holes) - 1) / 2) * span / (len(holes) + 1)
            feats.append({"id": f"h{i}", "type": "hole", "plane": "XY", "x": x * mm, "y": 0.0,
                          "offset": s["T"] * mm, "diameter": d * mm, "depth": s["T"] * mm})
        return {"version": 1, "units": "mm", "features": feats}

    def act(self, registry, action):
        if action == "coarse":
            return {"answer": self.e_n, "cost": 0.0, "tool": "bean.polygon_estimate@8"}
        props = registry.call("ez-cad.inspect", {"model": self._model()})["properties"]
        return {"answer": props["volume_mm3"], "cost": lab.FINE_COST, "tool": "ez-cad.inspect"}

    def truth(self):
        s = self.spec
        base = s["L"] * s["W"] if s["kind"] == "plate" else math.pi * (s["D"] / 2) ** 2
        return (base - sum(c * math.pi * (d / 2) ** 2 for c, d in s["actual"])) * s["T"] * IN3

    def verify(self, answer):
        err = abs(answer - self.truth()) / self.truth()
        return {"correct": err <= self.tol, "error": round(err, 8), "verified_by": self.reference}


def cad_tasks(family, seed, n, prefix):
    rng = random.Random(f"{family}:{seed}")
    out = []
    for i in range(n):
        T = rng.choice((0.125, 0.25, 0.375))
        if rng.random() < 0.5:
            L, W = rng.choice((4.0, 5.0, 6.0, 8.0)), rng.choice((2.0, 3.0, 4.0))
            count = rng.choice((2, 3, 4))
            d = rng.choice([x for x in (0.25, 0.5, 0.75) if L / (count + 3) > 1.3 * x and x < 0.5 * W])
            spec = {"kind": "plate", "L": L, "W": W, "T": T, "declared": [(count, d)]}
        else:
            D = rng.choice((4.0, 5.0, 6.0))
            count = rng.choice((2, 3))
            d = rng.choice((0.25, 0.375))
            spec = {"kind": "flange", "D": D, "T": T, "declared": [(count, d)]}
        spec["actual"] = list(spec["declared"])
        if family == "cad-undeclared":
            spec["actual"] = [(spec["declared"][0][0] + 2, spec["declared"][0][1])]
        out.append(CadVolume(f"{prefix}{seed}-{i}", family, spec, rng.choice(lab.TOLERANCES)))
    return out


class Tight:
    """Same problem, tolerance no available method can meet: the right move is to ask."""

    def __init__(self, task, tol=1e-9):
        self.t = task
        self.task_id, self.domain, self.family = task.task_id, task.domain, f"tight-{task.family}"
        self.tol = tol
        self.t.tol = tol

    def __getattr__(self, name):
        return getattr(self.t, name)


# ---------------------------------------------------------------- execution
def features(task, registry, obs_cache):
    hit = obs_cache.get(task.task_id)
    if hit is not None and hit[-1] is not task:
        # Lab035 run 1 reused another family's observation through a colliding
        # task id; refuse instead of silently mixing outcomes.
        raise ValueError(f"task id collision: {task.task_id}")
    if hit is None:
        obs = task.observe(registry)
        inner = getattr(task, "t", task)
        e_n = getattr(inner, "e_n", getattr(inner, "_coarse", None))
        e_half = getattr(inner, "e_half", None)
        if e_half is None:
            e_half = inner._estimate(registry, inner.coarse_n // 2)
        tol = task.tol
        rich = (4 * e_n - e_half) / 3
        gap = abs(e_n - e_half) / max(abs(e_n), 1e-12)
        corr = abs(rich - e_n) / max(abs(e_n), 1e-12)
        ctx = {"gap": max(-4, min(4, round(math.log2(max(gap, 1e-15) / tol)))),
               "tol": round(math.log10(tol))}
        raw = {"lgap": math.log2(max(gap, 1e-15) / tol), "lcorr": math.log2(max(corr, 1e-15) / tol),
               "ltol": math.log10(tol)}
        obs_cache[task.task_id] = (obs, ctx, raw, e_n, rich, task)
    return obs_cache[task.task_id][:5]


class Executor:
    """Runs a method on a task once; results are cached so every arm is judged on the same outcome."""

    def __init__(self, registry, cycle, neural):
        self.registry, self.cycle, self.neural = registry, cycle, neural
        self.obs, self.act_cache = {}, {}

    def base(self, task, action):
        features(task, self.registry, self.obs)  # collision guard
        key = (task.task_id, action)
        if key not in self.act_cache:
            self.act_cache[key] = task.act(self.registry, action)
        return self.act_cache[key]

    def lesson_action(self, task, method, frozen=True):
        obs, ctx, raw, _, _ = features(task, self.registry, self.obs)
        if method == "tabular_lesson":
            return self.cycle._policy_action("experienced", obs["state"], task.task_id) or "fine"
        return lab.ACTIONS[self.neural.choose(raw, explore=not frozen)]

    def run(self, task, method):
        obs, ctx, raw, e_n, rich = features(task, self.registry, self.obs)
        if method == ASK:
            return {"correct": None, "cost": obs["cost"], "reward": -obs["cost"], "tool": None}
        if method == "richardson":
            answer, cost, tool = rich, 0.0, "richardson(coarse n, n/2)"
        else:
            action = method if method in ("coarse", "fine") else self.lesson_action(task, method)
            res = self.base(task, action)
            answer, cost, tool = res["answer"], res["cost"], res["tool"]
        ok = task.verify(answer)["correct"]
        total = obs["cost"] + cost
        return {"correct": ok, "cost": total, "reward": (CORRECT if ok else WRONG) - total, "tool": tool}


def method_costs():
    return {"coarse": 0.0, "fine": lab.FINE_COST, "richardson": 0.0, "tabular_lesson": None,
            "neural_lesson": None, ASK: None}


# ------------------------------------------------------------------ the lab
def families(seed, n, registry, prefix):
    fams = {"spatial": lab.spatial_tasks(seed, n, prefix=f"{prefix}S"),
            "math": lab.math_tasks(seed, n, prefix=f"{prefix}M")}
    if "ez-cad.inspect" in registry.tools:
        fams["cad-plate"] = cad_tasks("cad-plate", seed, n, f"{prefix}C")
    return fams


def transfer_families(seed, n, registry):
    fams = {"periodic": lab.periodic_tasks(seed, n, prefix="TP"),
            "tight-spatial": [Tight(t) for t in lab.spatial_tasks(seed + 77, n, prefix="TT")]}
    if "ez-fea.axial_bar_solve" in registry.tools:
        fams["fea"] = lab.fea_tasks(seed, n, prefix="TF")
    if "ez-cad.inspect" in registry.tools:
        fams["cad-undeclared"] = cad_tasks("cad-undeclared", seed, n, "TU")
    return fams


def open_all(work, registry, seed, *, shuffled=False):
    init_store(str(work / "bean.sqlite"))
    cycle = ExperienceCycle(space=lab.SPACE, actions=lab.ACTIONS, policy_path=str(work / "policy.sqlite"),
                            bank_path=str(work / "bank.sqlite"), registry=registry, safe_action="fine")
    selector = MethodSelector(work / ("selector_null.sqlite" if shuffled else "selector.sqlite"), seed=seed)
    npath = work / "neural.json"
    neural = (NeuralQ.from_state(json.loads(npath.read_text()), seed=seed) if npath.exists()
              else NeuralQ(lab.ACTIONS, dim=256, hidden=(16,), lr=0.01, batch=8, train_every=1, seed=seed))
    return cycle, selector, neural


def train_session(work, registry, seed, n, *, shuffled=False):
    cycle, selector, neural = open_all(work, registry, seed, shuffled=shuffled)
    ex = Executor(registry, cycle, neural)
    fams = families(seed, n, registry, "tr")
    fams["tight-math"] = [Tight(t) for t in lab.math_tasks(seed + 91, max(10, n // 4), prefix="trT")]
    stream = [t for group in zip(*[fams[f] for f in fams if f != "tight-math"]) for t in group]
    stream += fams["tight-math"]
    random.Random(f"order:{seed}").shuffle(stream)
    rng = random.Random(f"null:{seed}")
    curve, rewards, predicted_vs_actual = [], [], []
    for i, task in enumerate(stream):
        obs, ctx, raw, _, _ = features(task, registry, ex.obs)
        method, plan = selector.choose(ctx, method_costs(), family=task.family, explore=True)
        out = ex.run(task, method)
        correct = out["correct"]
        if shuffled and correct is not None:
            correct = rng.random() < 0.5
        reward = (-out["cost"] if correct is None else (CORRECT if correct else WRONG) - out["cost"])
        selector.record(trial_id=task.task_id, context=ctx, method=method, family=task.family,
                        correct=correct, cost=out["cost"], reward=reward, predicted=plan)
        rewards.append(reward)
        predicted_vs_actual.append((plan["methods"][method].get("p_success"), correct))
        # The learned lessons practise on every task with their own choices (shadow learning).
        if not isinstance(task, Tight):
            cycle.run(task, learn=True)
        a = neural.choose(raw, explore=True)
        res = ex.base(task, lab.ACTIONS[a])
        ok = task.verify(res["answer"])["correct"]
        neural.observe(raw, a, (CORRECT if ok else WRONG) - res["cost"] - obs["cost"], None, True)
        if (i + 1) % 50 == 0:
            curve.append(round(statistics.fmean(rewards[-50:]), 3))
    (work / "neural.json").write_text(json.dumps(neural.to_state()))
    digests = {"selector": selector.digest(), "neural": neural.digest(),
               "tabular": hashlib.sha256(json.dumps(cycle.runtime.policy.q, sort_keys=True).encode()).hexdigest()}
    # Policy must be scored before SpongeTD will file it (its own rule): validation on fresh tasks.
    cycle.checkpoint(lab.spatial_tasks(seed + 5000, 30, prefix="val") + lab.math_tasks(seed + 5000, 10, prefix="valm"))
    report = selector.report()
    selector.close()
    cycle.close()
    get_store().close()
    return {"tasks": len(stream), "reward_curve_per_50": curve, "digests": digests, "selector_report": report}


def evaluate(work, registry, seed, n, train_digests):
    """Session 2: restart from disk, then judge every arm on the same unseen tasks."""
    cycle, selector, neural = open_all(work, registry, seed)
    null_sel = MethodSelector(work / "selector_null.sqlite", seed=seed, court=False)
    cold = MethodSelector(work / "selector_cold.sqlite", seed=seed, court=False)
    restored = {"selector": selector.digest() == train_digests["selector"],
                "neural": neural.digest() == train_digests["neural"],
                "tabular": hashlib.sha256(json.dumps(cycle.runtime.policy.q, sort_keys=True).encode()
                                          ).hexdigest() == train_digests["tabular"]}
    ex = Executor(registry, cycle, neural)
    dev = families(seed + 3000, 20, registry, "dev")
    dev_means = {m: statistics.fmean(ex.run(t, m)["reward"] for f in dev.values() for t in f) for m in FIXED}
    best_fixed = max(dev_means, key=dev_means.get)
    unseen = families(seed + 1000, n, registry, "un")
    transfer = transfer_families(seed + 2000, n, registry)
    results = {}
    for group, fams in (("unseen", unseen), ("transfer", transfer)):
        for fam, tasks in fams.items():
            arms = {m: [] for m in FIXED}
            arms.update({"selector": [], "cold_selector": [], "null_selector": [],
                         "best_fixed_on_dev": [], "oracle": []})
            chosen = []
            for t in tasks:
                obs, ctx, raw, _, _ = features(t, registry, ex.obs)
                per = {m: ex.run(t, m)["reward"] for m in FIXED}
                for m in FIXED:
                    arms[m].append(per[m])
                for name, sel in (("selector", selector), ("cold_selector", cold), ("null_selector", null_sel)):
                    m, _ = sel.choose(ctx, method_costs(), family=t.family, explore=False)
                    arms[name].append(per[m])
                    if name == "selector":
                        chosen.append(m)
                arms["best_fixed_on_dev"].append(per[best_fixed])
                arms["oracle"].append(max(per.values()))
            results[fam] = {"group": group, "n": len(tasks),
                            "mean_reward": {k: round(statistics.fmean(v), 4) for k, v in arms.items()},
                            "selector_choices": {m: chosen.count(m) for m in set(chosen)}}
    # Online revision: keep learning inside each transfer family (bandit feedback only).
    online = {}
    for fam, tasks in transfer_families(seed + 4000, 2 * n, registry).items():
        rewards, conflicts = [], 0
        for t in tasks:
            obs, ctx, raw, _, _ = features(t, registry, ex.obs)
            m, plan = selector.choose(ctx, method_costs(), family=t.family, explore=True)
            out = ex.run(t, m)
            rec = selector.record(trial_id=t.task_id, context=ctx, method=m, family=t.family,
                                  correct=out["correct"], cost=out["cost"], reward=out["reward"], predicted=plan)
            conflicts += bool(rec.get("conflict"))
            rewards.append(out["reward"])
        h = len(rewards) // 2
        online[fam] = {"first_half": round(statistics.fmean(rewards[:h]), 4),
                       "second_half": round(statistics.fmean(rewards[h:]), 4),
                       "conflicts_filed": conflicts}
    report = selector.report()
    for s in (selector, null_sel, cold):
        s.close()
    cycle.close()
    get_store().close()
    return {"restored_exactly": restored, "dev_means": {k: round(v, 4) for k, v in dev_means.items()},
            "best_fixed_on_dev": best_fixed, "results": results, "online_revision": online,
            "selector_report_after": report}


def run_seed(seed, n_train, n_test):
    base = ToolRegistry()
    register_estimation_tools(base)
    coverage = register_ecosystem_tools(base)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        train = train_session(work, base, seed, n_train)
        # Null selector: same stream, coin-flip outcomes, its own journal in the same work dir.
        (work / "nullrun").mkdir()
        null = train_session(work / "nullrun", base, seed, n_train, shuffled=True)
        (work / "selector_null.sqlite").write_bytes((work / "nullrun" / "selector_null.sqlite").read_bytes())
        ev = evaluate(work, base, seed, n_test, train["digests"])
    return {"schema": SCHEMA, "seed": seed,
            "tools": {c["program"]: {"status": c["status"], "tools": len(c["tools"]), "reason": c.get("reason")}
                      for c in coverage},
            "train": train, "null_train_tasks": null["tasks"], "evaluation": ev}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default="1,2,3,4,5,6,7,8")
    p.add_argument("--train", type=int, default=100)
    p.add_argument("--test", type=int, default=40)
    p.add_argument("--output", default="experiments/learning_integrity/evidence/lab033")
    a = p.parse_args(argv)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    for seed in map(int, a.seeds.split(",")):
        target = out / f"seed{seed}.json"
        if target.exists():
            continue
        r = run_seed(seed, a.train, a.test)
        target.write_text(json.dumps(r, sort_keys=True) + "\n")
        print(seed, {f: (v["mean_reward"]["selector"], v["mean_reward"]["best_fixed_on_dev"],
                         v["mean_reward"]["oracle"]) for f, v in r["evaluation"]["results"].items()}, flush=True)


if __name__ == "__main__":
    sys.exit(main())
