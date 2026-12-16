"""Lab030: does neural function approximation generalize where tabular Q cannot?

Environment: the existing Lab027 KeyDoor procedural maze family
(``bean.optimization.intuition_maze``), same disjoint train/validation/holdout
seed splits.

Two observation regimes (declared before any run):
* ``engineered`` - Lab027's original compact observation (signs of dx/dy,
  capped distance, 4 wall bits). Tabular Q is expected to do well here.
* ``rich`` - exact dx, dy, has_key and the full 8-cell wall neighbourhood.
  Far more distinct states; a table must see each exactly to learn it.

Arms, identical training episodes, identical epsilon schedule, identical
evaluation controller (SpongeIntuition with fixed, pre-declared penalties):
* ``cold``     - untrained SpongeTD (all-zero Q) - controller-only baseline
* ``tabular``  - existing SpongeTD
* ``neural``   - new stdlib NeuralQ

Nothing is tuned on the holdout split. Learning curves use the validation
split. Seeds, every holdout episode and failures are written to the evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from bean.neural.adapters import IntuitionView
from bean.neural.q_network import NeuralQ
from bean.optimization.intuition_maze import (ACTIONS, MOVES, KeyDoor, bootstrap,
                                              metrics, split)
from bean.optimization.sponge_intuition import SpongeIntuition
from bean.optimization.sponge_td import SpongeTD

SCHEMA = "bean.neural.lab030.maze_generalization.v1"
# Pre-declared controller settings (not selected on any split).
PLAIN = (0.0, 0.0)
INTUITION = (0.12, 0.05)
NEURAL_CONFIG = dict(dim=1024, hidden=(32,), lr=0.003, gamma=0.95, batch=16,
                     train_every=2, target_sync=200)
TABULAR_CONFIG = dict(alpha=.24, gamma=.96, epsilon=.1)


def observe(env, regime):
    if regime == "engineered":
        return list(env.obs())
    goal = env.exit if env.has_key else env.key
    x, y = env.pos
    ring = [int(not env.free((x + dx, y + dy)))
            for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
    return ["keydoor-rich-v1", int(env.has_key), goal[0] - x, goal[1] - y, *ring]


def epsilon_at(i, n):
    return max(.045, .70 * (1 - i / n) ** 2)


class TabularArm:
    def __init__(self, path, seed):
        self.policy = SpongeTD(path, actions=ACTIONS, seed=seed, **TABULAR_CONFIG)

    def act(self, state, eps):
        q = self.policy.values(state)
        if self.policy.rng.random() < eps:
            return self.policy.rng.randrange(4)
        best = max(q)
        return self.policy.rng.choice([i for i, v in enumerate(q) if v == best])

    def learn(self, s, a, r, s2, done):
        self.policy.learn(s, a, r, s2, done)

    def view(self):
        return self.policy

    def size(self):
        return {"q_states": len(self.policy.q)}

    def close(self):
        self.policy.close()


class NeuralArm:
    def __init__(self, seed):
        self.q = NeuralQ(ACTIONS, seed=seed, **NEURAL_CONFIG)

    def act(self, state, eps):
        self.q.epsilon = eps
        return self.q.choose(state)

    def learn(self, s, a, r, s2, done):
        self.q.observe(s, a, r, None if done else s2, done)

    def view(self):
        return IntuitionView(self.q)

    def size(self):
        return {**self.q.net.parameter_count(), "gradient_updates": self.q.updates}

    def close(self):
        pass


def evaluate(view, seeds, regime, settings, rng_offset):
    rows = []
    for seed in seeds:
        env = KeyDoor(seed)
        ctl = SpongeIntuition(view, seed=seed + rng_offset, visit_penalty=settings[0],
                              revisit_penalty=settings[1], lookback=10)
        while not env.done:
            avail = env.destinations()
            action = ctl.choose(observe(env, regime), location_ref=list(env.pos),
                                legal_actions=list(avail) or list(range(4)),
                                candidate_destinations={a: list(p) for a, p in avail.items()})
            env.move(action)
        rows.append({"seed": seed, "passed": bool(env.pos == env.exit and env.has_key),
                     "steps": env.steps})
    return rows


def run_one(regime, arm_name, run_seed, train_n, val_ids, hold_ids, curve_at, tmp):
    arm = (TabularArm(Path(tmp) / f"{regime}-{arm_name}-{run_seed}.sqlite", run_seed)
           if arm_name in ("tabular", "cold") else NeuralArm(run_seed))
    train_ids = split("train", train_n)
    curve, train_rows = [], []
    started = time.time()
    try:
        if arm_name != "cold":
            for i, seed in enumerate(train_ids):
                env = KeyDoor(seed)
                eps = epsilon_at(i, len(train_ids))
                while not env.done:
                    s = observe(env, regime)
                    a = arm.act(s, eps)
                    r, done = env.move(a)
                    arm.learn(s, a, r, observe(env, regime), done)
                train_rows.append({"seed": seed, "passed": bool(env.pos == env.exit and env.has_key),
                                   "steps": env.steps})
                if i + 1 in curve_at:
                    m = metrics(evaluate(arm.view(), val_ids, regime, PLAIN, 991))
                    curve.append({"episodes": i + 1, "validation_plain": m})
        train_seconds = time.time() - started
        hold = {name: evaluate(arm.view(), hold_ids, regime, cfg, 345235)
                for name, cfg in (("plain", PLAIN), ("intuition", INTUITION))}
        return {"regime": regime, "arm": arm_name, "run_seed": run_seed,
                "train_episodes": len(train_rows), "train_seconds": round(train_seconds, 2),
                "train_last_200": metrics(train_rows[-200:]) if train_rows else None,
                "model_size": arm.size(), "curve": curve,
                "holdout": {k: metrics(v) for k, v in hold.items()},
                "holdout_rows": hold}
    finally:
        arm.close()


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="experiments/neural_learning/evidence/lab030")
    p.add_argument("--train", type=int, default=1500)
    p.add_argument("--validation", type=int, default=60)
    p.add_argument("--holdout", type=int, default=240)
    p.add_argument("--seeds", default="1,2,3")
    p.add_argument("--regimes", default="engineered,rich")
    p.add_argument("--arms", default="cold,tabular,neural")
    a = p.parse_args(argv)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    val_ids, hold_ids = split("validation", a.validation), split("holdout", a.holdout)
    curve_at = sorted({x for x in (100, 300, 600, 1000, a.train) if x <= a.train})
    with tempfile.TemporaryDirectory() as tmp:
        for regime in a.regimes.split(","):
            for arm in a.arms.split(","):
                for s in map(int, a.seeds.split(",")):
                    if arm == "cold" and s != int(a.seeds.split(",")[0]):
                        continue  # cold is deterministic given controller seeds
                    target = out / f"run-{regime}-{arm}-{s}.json"
                    if target.exists():
                        continue
                    r = run_one(regime, arm, s, a.train, val_ids, hold_ids, curve_at, tmp)
                    r["schema"] = SCHEMA
                    r["config"] = {"neural": NEURAL_CONFIG, "tabular": TABULAR_CONFIG,
                                   "plain": PLAIN, "intuition": INTUITION,
                                   "holdout_seed_sha256": hashlib.sha256(
                                       json.dumps(hold_ids).encode()).hexdigest()}
                    target.write_text(json.dumps(r, sort_keys=True) + "\n")
                    print(regime, arm, s, r["holdout"], r["train_seconds"], flush=True)


if __name__ == "__main__":
    sys.exit(main())
