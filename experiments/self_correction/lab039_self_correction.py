"""Lab039: does acting on its own diagnoses make BEAN decide better? Implements PREREGISTRATION.md."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import tempfile
from pathlib import Path

from bean.cognition.self_knowledge import SelfKnowledge
from bean.learning.method_selection import ASK, MethodSelector
from bean.memory.identity import bootstrap_identity
from bean.memory.session import begin_session
from bean.memory.store import get_store, init_store
from bean.relationship.relationship_store import RelationshipStore
from bean.relationship.trust_model import TrustModel
from bean.world.model_store import ModelStore

HERE = Path(__file__).resolve().parent
SCHEMA = "bean.lab039.self_correction.v1"
COSTS = {"fast": 1.0, "careful": 6.0, ASK: None}
SPENT = {"fast": 1.0, "careful": 6.0, ASK: 1.0}


def draw(*key):
    """Uniform [0,1) fixed by key: identical in both arms."""
    h = hashlib.sha256(json.dumps(key).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2 ** 64


def scenario(name, seed):
    """Yield (trial, context, true success probabilities, reporter) for each trial."""
    if name == "drift":
        for i in range(120):
            yield i, {"kind": "d"}, {"fast": 0.95 if i < 40 else 0.05, "careful": 0.95}, "host"
    elif name == "wrong_feedback":
        for i in range(150):
            src = "honest" if draw(seed, name, i, "src") < 0.6 else "faulty"
            yield i, {"kind": i % 2}, {"fast": 0.9, "careful": 0.95}, src
    elif name == "confound":
        for i in range(150):
            hard = int(draw(seed, name, i, "hard") < 0.5)
            yield i, {"hard": hard}, {"fast": 0.1 if hard else 0.95, "careful": 0.95}, "senior" if hard else "junior"
    elif name == "stationary":
        for i in range(120):
            yield i, {"kind": "s"}, {"fast": 0.9, "careful": 0.95}, "host"


def run_arm(name, seed, corrected, work, shadow=False):
    init_store(str(work / f"{name}-{corrected}.sqlite3"))
    bootstrap_identity()
    session = begin_session()
    ModelStore()
    path = work / f"sel-{name}-{corrected}.sqlite"
    sel = MethodSelector(path, seed=seed, court=False)
    sk = SelfKnowledge({"selector": path}, selector=sel if corrected else None,
                       trust_model=TrustModel() if corrected else None, self_correct=corrected)
    rows, actions = [], []
    for i, ctx, truth, src in scenario(name, seed):
        m, plan = sel.choose(ctx, COSTS, family=name, explore=True)
        shadow_grade = None
        if m == ASK:
            true_ok, reported = None, None
            reward = -SPENT[ASK]
            if shadow:      # the answer received grades fast's shadow answer (same reporter); costs 1 more
                fast_ok = draw(seed, name, i, "fast") < truth["fast"]
                shadow_grade = {"fast": False if src == "faulty" else fast_ok}
                reward -= SPENT["fast"]
        else:
            true_ok = draw(seed, name, i, m) < truth[m]
            reported = False if src == "faulty" else true_ok
            reward = (10.0 if true_ok else -20.0) - SPENT[m]
        sel.record(trial_id=f"{name}-{i}", context=ctx, method=m, family=name, correct=reported,
                   cost=SPENT[m] + (SPENT["fast"] if shadow_grade else 0.0), reward=reward, predicted=plan,
                   feedback_source=src, shadow=shadow_grade)
        rows.append({"i": i, "method": m, "true_ok": true_ok, "reward": reward,
                     "p": plan["methods"][m].get("p_success")})
        if (i + 1) % 5 == 0:
            actions += sk.sync(session)["actions"]
    revisions = [{k: r[k] for k in ("kind", "family", "method", "before_index", "source")} for r in sel.revisions]
    trust = {}
    for who in ("faulty", "honest", "senior", "junior"):
        rel = RelationshipStore().get_relationship(who)
        if rel:
            trust[who] = rel["trust_score"]
    sel.close()
    get_store().close()
    return {"rows": rows, "revisions": revisions, "actions": actions, "trust": trust}


def run_seed(seed, shadow=False):
    out = {"schema": SCHEMA, "seed": seed, "shadow": shadow, "preregistration": "experiments/self_correction/PREREGISTRATION.md",
           "scenarios": {}}
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("drift", "wrong_feedback", "confound", "stationary"):
            out["scenarios"][name] = {arm: run_arm(name, seed, arm == "corrected", Path(tmp), shadow)
                                      for arm in ("plain", "corrected")}
    return out


def mean_reward(rows, start):
    r = [x["reward"] for x in rows if x["i"] >= start]
    return statistics.fmean(r)


def latency(rows, change=40):
    """Trials after the change until 5 consecutive non-fast choices begin."""
    post = [x for x in rows if x["i"] >= change]
    for j in range(len(post) - 4):
        if all(x["method"] != "fast" for x in post[j:j + 5]):
            return j
    return None


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    D = {"drift": 40, "wrong_feedback": 50, "confound": 0, "stationary": 0}
    diffs = {k: [] for k in D}
    for r in runs:
        for k, start in D.items():
            sc = r["scenarios"][k]
            diffs[k].append(mean_reward(sc["corrected"]["rows"], start) - mean_reward(sc["plain"]["rows"], start))
    d1 = (sum(d > 0 for d in diffs["drift"]), statistics.fmean(diffs["drift"]))
    d2 = sum(d > 0 for d in diffs["wrong_feedback"])
    d3 = sum(not any(v["kind"] == "distrust_source" for v in r["scenarios"]["confound"]["corrected"]["revisions"])
             for r in runs)
    d4 = sum(not r["scenarios"]["stationary"]["corrected"]["revisions"] for r in runs)
    lat = {arm: [latency(r["scenarios"]["drift"][arm]["rows"]) for r in runs] for arm in ("plain", "corrected")}
    res = {
        "seeds": len(runs),
        "D1": {"seeds_better": d1[0], "mean_diff": round(d1[1], 4), "pass": d1[0] >= 14 and d1[1] > 0},
        "D2": {"seeds_better": d2, "mean_diff": round(statistics.fmean(diffs["wrong_feedback"]), 4), "pass": d2 >= 16},
        "D3": {"seeds_without_distrust": d3, "mean_reward_diff": round(statistics.fmean(diffs["confound"]), 4),
               "pass": d3 >= 19},
        "D4": {"seeds_without_revision": d4, "mean_reward_diff": round(statistics.fmean(diffs["stationary"]), 4),
               "pass": d4 >= 19},
        "drift_switch_latency_median": {a: statistics.median([x for x in v if x is not None] or [None])
                                        if any(x is not None for x in v) else None for a, v in lat.items()},
        "drift_switch_never": {a: sum(x is None for x in v) for a, v in lat.items()},
        "faulty_trust_mean": statistics.fmean(r["scenarios"]["wrong_feedback"]["corrected"]["trust"].get("faulty", 0.5)
                                              for r in runs),
        "wrong_feedback_revisions": sum(bool(r["scenarios"]["wrong_feedback"]["corrected"]["revisions"]) for r in runs),
        "drift_revisions": sum(bool(r["scenarios"]["drift"]["corrected"]["revisions"]) for r in runs),
    }
    res["all_pass"] = all(res[k]["pass"] for k in ("D1", "D2", "D3", "D4"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default=",".join(str(i) for i in range(1, 21)))
    p.add_argument("--output", default=str(HERE / "evidence"))
    p.add_argument("--evaluate", action="store_true")
    p.add_argument("--shadow", action="store_true", help="Lab040: grade fast in shadow when asking")
    a = p.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        res = evaluate(sorted(out.glob("seed*.json")))
        (out / "result.json").write_text(json.dumps(res, indent=2, sort_keys=True))
        print(json.dumps(res, indent=2, sort_keys=True))
        return
    for s in [int(x) for x in a.seeds.split(",")]:
        r = run_seed(s, a.shadow)
        (out / f"seed{s}.json").write_text(json.dumps(r, sort_keys=True))
        print(s, {k: len(v["corrected"]["revisions"]) for k, v in r["scenarios"].items()}, flush=True)


if __name__ == "__main__":
    main()
