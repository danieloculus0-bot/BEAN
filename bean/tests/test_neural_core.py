"""BEAN stdlib neural learning: math, persistence, generalization, service gates.

All data is synthetic. These tests prove mechanisms (gradients are correct,
weights change from experience, learning transfers to unseen inputs,
checkpoints restore exactly, holdout data is never trained on, unverified
models are not promoted). They do not prove general intelligence.
"""
import json
import math
import random

import pytest

from bean.neural.features import FeatureHasher, text_tokens
from bean.neural.nn import SparseMLP, huber_grad, logistic_grad
from bean.neural.q_network import NeuralQ
from bean.neural.recall import LearnedRecall
from bean.neural.service import (MIN_HOLDOUT, NeuralLearningService,
                                 register_neural_handlers, split_for)
from bean.neural.adapters import IntuitionView
from bean.optimization.sponge_intuition import SpongeIntuition
from bean.optimization.sponge_td import SpongeTD


# ------------------------------------------------------------------ network
@pytest.mark.parametrize("activation", ["tanh", "leaky_relu"])
@pytest.mark.parametrize("row_init", ["gauss", "zero"])
def test_gradients_match_finite_differences(activation, row_init):
    net = SparseMLP(64, 3, hidden=(5, 4), seed=3, activation=activation, row_init=row_init)
    # Nonzero rows so zero-init still exercises every path.
    for idx in (2, 17, 40):
        net.rows[idx] = [0.1 * (i + 1) * (-1) ** idx for i in range(5)]
    x, target = [(2, 1.0), (17, -0.5), (40, 2.0)], [0.3, -1.0, 2.0]

    def loss():
        return 0.5 * sum((a - b) ** 2 for a, b in zip(net.predict(x), target))

    out, cache = net.forward(x, train=True)
    net.zero_grad()
    net.backward(cache, [a - b for a, b in zip(out, target)])
    checks = [(net.rows[17], net.g_rows[17]), (net.W[0][1], net.g_W[0][1]),
              (net.W[1][2], net.g_W[1][2]), (net.b0, net.g_b0), (net.b[1], net.g_b[1])]
    for params, grads in checks:
        for j in range(len(params)):
            old = params[j]
            params[j] = old + 1e-6
            up = loss()
            params[j] = old - 1e-6
            down = loss()
            params[j] = old
            assert abs((up - down) / 2e-6 - grads[j]) < 1e-6


def test_training_reduces_loss_and_changes_weights():
    rng = random.Random(0)
    net = SparseMLP(128, 1, hidden=(8,), seed=1, lr=0.01)
    data = []
    for _ in range(200):
        a, b = rng.randrange(64), 64 + rng.randrange(64)
        data.append(([(a, 1.0), (b, 1.0)], 1.0 if (a % 2) == (b % 2) else -1.0))

    def mse():
        return sum((net.predict(x)[0] - y) ** 2 for x, y in data) / len(data)

    before, w_before = mse(), json.dumps(net.to_state(include_optimizer=False))
    for _ in range(30):
        for i in range(0, len(data), 16):
            net.zero_grad()
            for x, y in data[i:i + 16]:
                out, cache = net.forward(x, train=True)
                net.backward(cache, [out[0] - y])
            net.step()
    assert mse() < 0.5 * before
    assert json.dumps(net.to_state(include_optimizer=False)) != w_before


def test_inference_does_not_grow_parameters_and_state_roundtrips_exactly():
    net = SparseMLP(1000, 2, hidden=(6,), seed=9)
    net.predict([(5, 1.0), (999, 2.0)])
    assert net.rows == {}
    out, cache = net.forward([(5, 1.0)], train=True)
    net.backward(cache, [1.0, -1.0])
    net.step()
    clone = SparseMLP.from_state(json.loads(json.dumps(net.to_state())))
    probe = [(5, 1.0), (7, -1.0), (998, 0.5)]
    assert clone.predict(probe) == net.predict(probe)
    assert clone.to_state() == net.to_state()


def test_rejects_corrupt_or_nonfinite_state_and_input():
    net = SparseMLP(32, 1, hidden=(3,))
    state = net.to_state()
    state["b0"][0] = float("nan")
    with pytest.raises(ValueError):
        SparseMLP.from_state(state)
    with pytest.raises(ValueError):
        SparseMLP.from_state({"schema": "other"})
    with pytest.raises(ValueError):
        net.predict([(99, 1.0)])
    with pytest.raises(ValueError):
        net.predict([(1, float("inf"))])


def test_loss_helpers():
    assert huber_grad(3.0, 0.0)[1] == 1.0 and huber_grad(0.5, 0.0)[1] == 0.5
    loss, d = logistic_grad(0.0, 1)
    assert math.isclose(loss, math.log(2)) and math.isclose(d, -0.5)


# ------------------------------------------------------------------ features
def test_feature_hashing_is_deterministic_and_bounded():
    a, b = FeatureHasher(256, salt="s"), FeatureHasher(256, salt="s")
    obs = {"pos": [1, -2], "has_key": True, "label": "door", "temp": 21.5}
    assert a.encode(obs) == b.encode(obs)
    assert all(0 <= i < 256 and math.isfinite(v) for i, v in a.encode(obs))
    assert FeatureHasher(256, salt="other").encode(obs) != a.encode(obs)
    with pytest.raises(ValueError):
        a.encode({"x": float("nan")})
    assert text_tokens("Where is the CAR parked?") == ["car", "parked"]


def test_pair_features_are_generic_for_exact_matches():
    h = FeatureHasher(1 << 20)
    feats = dict(h.encode_pair("ralo car", "Ralo automobile parked"))
    # The matched word's identity gets no feature of its own ...
    assert h.index("x:ralo|ralo")[0] not in feats
    # ... the match is carried by generic features, and the learnable
    # association between DIFFERENT words is present.
    assert feats[h.index("lex:count")[0]] == h.index("lex:count")[1] * 1.0
    assert h.index("x:car|automobile")[0] in feats


# ------------------------------------------------------------------ NeuralQ
def _bandit_reward(x, action):
    return 1.0 if (action == 1) == (x > 0) else -1.0


def test_neural_q_generalizes_to_unseen_states_where_tabular_cannot(tmp_path):
    rng = random.Random(4)
    train_x = [rng.choice([-1, 1]) * rng.uniform(0.5, 50) for _ in range(400)]
    unseen = [v for v in (-37.3, -12.1, -3.3, 2.2, 9.9, 44.4)]
    neural = NeuralQ(("a", "b"), dim=128, hidden=(8,), lr=0.01, epsilon=0.3,
                     batch=8, train_every=1, seed=2)
    tab = SpongeTD(tmp_path / "t.sqlite", actions=("a", "b"), epsilon=0.3, seed=2)
    for x in train_x:
        s = {"x": round(x, 3)}
        a = neural.choose(s)
        neural.observe(s, a, _bandit_reward(x, a), None, True)
        b = tab.choose(s)
        tab.learn(s, b, _bandit_reward(x, b), None, True)
    neural_right = sum(neural.choose({"x": v}, explore=False) == (1 if v > 0 else 0)
                       for v in unseen)
    # Tabular has never seen these exact states: all-zero Q, so its choice
    # carries no learned information (it always picks the first action).
    tab_values = [tab.q.get(tab.key({"x": v})) for v in unseen]
    tab.close()
    assert neural_right == len(unseen)
    assert tab_values == [None] * len(unseen)


def test_neural_q_state_roundtrip_and_intuition_view():
    q = NeuralQ(("up", "right", "down", "left"), dim=256, hidden=(6,), seed=1, batch=4)
    for i in range(20):
        q.observe([i % 3, 1], i % 4, 0.5, [i % 3, 2], False)
    clone = NeuralQ.from_state(json.loads(json.dumps(q.to_state(include_replay=True))), seed=1)
    assert clone.values([1, 1]) == q.values([1, 1]) and len(clone.replay) == len(q.replay)
    ctl = SpongeIntuition(IntuitionView(q), seed=3)
    action = ctl.choose([1, 1], location_ref=[0, 0], legal_actions=[0, 2])
    assert action in (0, 2)


# --------------------------------------------------------------- recall
def _world():
    groups = [("car", "automobile"), ("phone", "handset"), ("badge", "keycard"),
              ("laptop", "notebook"), ("dog", "puppy"), ("bike", "bicycle")]
    names = ["Ralo", "Mimi", "Tenvor", "Quazel", "Bridan", "Feygro", "Hulix", "Junkal"]
    mem = [(f"{n}-{g}", f"{n} {groups[g][1]} note {g}") for n in names for g in range(len(groups))]
    return groups, names, mem


def test_learned_recall_transfers_association_to_new_people():
    groups, names, mem = _world()
    model = LearnedRecall(dim=4096, seed=0)
    train_names, new_names = names[:5], names[5:]
    rng = random.Random(1)
    events = []
    for _ in range(150):
        n, g = rng.choice(train_names), rng.randrange(len(groups))
        shown_ids = {f"{n}-{g}"} | {f"{rng.choice(train_names)}-{rng.randrange(len(groups))}"
                                    for _ in range(5)}
        shown = [{"memory_id": i, "text": dict(mem)[i]} for i in sorted(shown_ids)]
        if len(shown) < 2:
            continue
        events.append({"query": f"{n} {groups[g][0]}", "shown": shown, "helpful": [f"{n}-{g}"]})
    model.fit(events, max_epochs=8)
    tests = [(f"{n} {groups[g][0]}", f"{n}-{g}") for n in new_names for g in range(len(groups))]
    hits = sum(model.rank(q, mem, limit=1)[0]["memory_id"] == mid for q, mid in tests)
    # Lexical overlap alone ties all of a person's memories ("car" never
    # appears in memory text), so it cannot exceed chance (1/6) here.
    assert hits / len(tests) > 0.6


# --------------------------------------------------------------- service
def _q_episode(svc, eid, target):
    out = svc.choose(episode_id=eid, domain="toy", state={"t": target},
                     actions=["a", "b"], legal_actions=["a", "b"])
    reward = 1.0 if out["action_index"] == (1 if target > 0 else 0) else -1.0
    return out, svc.feedback(episode_id=eid, reward=reward, done=True)


def test_service_never_trains_on_holdout_and_gates_promotion(tmp_path):
    svc = NeuralLearningService(tmp_path / "n.sqlite", q_config={
        "dim": 128, "hidden": (8,), "lr": 0.01, "batch": 4, "train_every": 1})
    splits = set()
    for i in range(30):
        out, fb = _q_episode(svc, f"e{i}", 1 if i % 2 else -1)
        assert fb["learned_online"] == (out["split"] == "train")
        splits.add(out["split"])
    assert splits == {"train", "holdout"}
    first = svc.consolidate(kind="q", domain="toy")
    assert first["decision"] == "insufficient_holdout_evidence" and not first["promoted"]
    for i in range(30, 260):
        _q_episode(svc, f"e{i}", 1 if i % 2 else -1)
    second = svc.consolidate(kind="q", domain="toy")
    assert second["holdout_samples"] >= MIN_HOLDOUT
    assert second["decision"] in ("promoted", "rejected_not_better")
    history = svc.history()
    assert [h["decision"] for h in history][-1] == "insufficient_holdout_evidence"
    status = svc.status()
    assert status["dependencies"] == "python_standard_library_only"
    assert status["labels_and_rewards_verified"] is False
    promoted = second["promoted"]
    probe = svc._q["toy"]["working"].values({"t": 5})
    svc.close()
    again = NeuralLearningService(tmp_path / "n.sqlite")
    again.journal.verify()
    if promoted:
        assert again._q["toy"]["working"].values({"t": 5}) == probe
    assert len(again.history()) == 2
    again.close()


def test_split_assignment_is_deterministic_and_roughly_twenty_percent():
    ids = [f"x{i}" for i in range(2000)]
    held = sum(split_for(i) == "holdout" for i in ids)
    assert [split_for(i) for i in ids[:50]] == [split_for(i) for i in ids[:50]]
    assert 300 < held < 500


def test_recall_feedback_validation_and_lexical_until_promoted(tmp_path):
    svc = NeuralLearningService(tmp_path / "r.sqlite")
    cands = [{"memory_id": "a", "text": "Ralo automobile parked"},
             {"memory_id": "b", "text": "Mimi car stored"}]
    out = svc.recall(query="ralo car", candidates=cands, explore=1)
    assert out["mode"] == "lexical_baseline_no_promoted_model"
    assert out["exploration_status"].startswith("provisional")
    with pytest.raises(ValueError):
        svc.recall_feedback(query="q", shown=cands, helpful=["a", "b"])
    with pytest.raises(ValueError):
        svc.recall_feedback(query="q", shown=cands, helpful=["zzz"])
    res = svc.recall_feedback(query="ralo car", shown=cands, helpful=["a"])
    assert res["recorded"] and res["split"] in ("train", "holdout")
    svc.close()


def test_inbox_registration():
    class Inbox:
        def __init__(self):
            self.handlers = {}

        def register(self, name, fn):
            self.handlers[name] = fn

    class Msg:
        args = {}

    class Svc:
        def status(self):
            return {"ok": True}

    inbox = register_neural_handlers(Inbox(), Svc())
    assert {"neural_choose", "neural_feedback", "neural_recall", "neural_recall_feedback",
            "neural_consolidate", "neural_history", "neural_status"} <= set(inbox.handlers)
    assert inbox.handlers["neural_status"](Msg(), None) == {"ok": True}


def test_recall_claims_handler_reads_canonical_world_claims(tmp_path):
    import sqlite3
    from bean.world.model_store import CLAIMS_SCHEMA

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(CLAIMS_SCHEMA)
    for cid, text in (("c1", "Ralo automobile parked lot"), ("c2", "Mimi car stored ramp"),
                      ("c3", "Unrelated telemetry reading")):
        conn.execute("INSERT INTO world_claims(claim_id,key,content,category,source_type,"
                     "confidence,active) VALUES (?,?,?,?,?,?,1)",
                     (cid, "k." + cid, text, "environment", "synthetic", 0.5))

    class Inbox:
        handlers = {}

        def register(self, name, fn):
            self.handlers[name] = fn

    class Msg:
        args = {"query": "where is the ralo car", "explore": 1}

    svc = NeuralLearningService(tmp_path / "n.sqlite")
    inbox = register_neural_handlers(Inbox(), svc, claims_conn=lambda: conn)
    out = inbox.handlers["neural_recall_claims"](Msg(), None)
    ids = {r["memory_id"] for r in out["results"]} | {r["memory_id"] for r in out["exploration"]}
    # Candidates include memories with NO shared word (c3) for exploration.
    assert {"c1", "c2"} <= {r["memory_id"] for r in out["results"]}
    assert ids <= {"c1", "c2", "c3"} and out["truth_verified"] is False
    svc.close()
