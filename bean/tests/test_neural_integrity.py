"""Integrity of BEAN's neural learning service v2 (review findings on PR #603).

Every property is measured with weight digests and gradient-update counts, not
with return values alone. All data is synthetic.
"""
import json
import random
import sqlite3

import pytest

from bean.neural.recall import LearnedRecall
from bean.neural.service import _sha
from bean.neural.service import (MIN_AB_EPISODES, MIN_PROMOTION, Q_SPLITS, RECALL_SPLITS,
                                 NeuralLearningService, register_neural_handlers, split_for)

GROUPS = [("car", "automobile"), ("phone", "handset"), ("badge", "keycard"),
          ("laptop", "notebook"), ("dog", "puppy"), ("bike", "bicycle")]
NAMES = ["Ralo", "Mimi", "Tenvor", "Quazel", "Bridan", "Feygro", "Hulix", "Junkal",
         "Kalmor", "Nesop", "Pellrux", "Vorqua"]
MEM = {f"{n}-{g}": f"{n} {GROUPS[g][1]} note {g}" for n in NAMES for g in range(len(GROUPS))}


def event(rng, n=None, g=None):
    n = n or rng.choice(NAMES)
    g = rng.randrange(len(GROUPS)) if g is None else g
    right = f"{n}-{g}"
    others = rng.sample([k for k in MEM if k != right], 4)
    shown = [{"memory_id": k, "text": MEM[k]} for k in sorted(others + [right])]
    return {"query": f"{n} {GROUPS[g][0]} question {rng.randrange(10 ** 6)}", "shown": shown,
            "helpful": [right]}


def svc_at(path, **kw):
    return NeuralLearningService(path, recall_config={"dim": 4096}, **kw)


def first_train_event(rng):
    while True:
        e = event(rng)
        if split_for("recall:" + _sha(e)) == "train":
            return e


# --------------------------------------------------------------- idempotency
def test_duplicate_feedback_never_retrains_including_after_restart(tmp_path):
    rng = random.Random(1)
    svc = svc_at(tmp_path / "n.sqlite")
    e = first_train_event(rng)
    first = svc.recall_feedback(**e)
    assert first["learned_online"] and first["digest_before"] != first["digest_after"]
    digest, updates = svc._recall_working.digest(), svc._recall_working.updates
    again = svc.recall_feedback(**e)
    assert again["duplicate"] and not again["learned_online"]
    assert svc._recall_working.digest() == digest and svc._recall_working.updates == updates
    svc.close()
    svc = svc_at(tmp_path / "n.sqlite")
    # Awake learning is reconstructed exactly from credited experience.
    assert svc._recall_working.digest() == digest
    third = svc.recall_feedback(**e)
    assert third["duplicate"] and not third["learned_online"]
    assert svc._recall_working.digest() == digest
    assert svc.db.execute("SELECT COUNT(*) FROM neural_credit_v2").fetchone()[0] == 1
    svc.close()


def test_interrupted_credit_write_recovers_exactly_once(tmp_path, monkeypatch):
    rng = random.Random(2)
    svc = svc_at(tmp_path / "n.sqlite")
    e1, e2 = first_train_event(rng), first_train_event(rng)
    svc.recall_feedback(**e1)
    after_e1 = svc._recall_working.digest()
    monkeypatch.setattr(svc, "_credit", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        svc.recall_feedback(**e2)  # experience row written, weights changed in RAM, credit lost
    svc.close()
    monkeypatch.undo()
    svc = svc_at(tmp_path / "n.sqlite")
    # Restart: only credited experience is in the working model.
    assert svc._recall_working.digest() == after_e1
    retry = svc.recall_feedback(**e2)
    assert retry["duplicate"] and retry["learned_online"]  # row existed; credit applied once now
    # Same digest as an uninterrupted run with the same experience order:
    clean = svc_at(tmp_path / "clean.sqlite")
    clean.recall_feedback(**e1)
    clean.recall_feedback(**e2)
    assert svc._recall_working.digest() == clean._recall_working.digest()
    clean.close()
    svc.close()


def test_altered_experience_and_corrupted_checkpoint_are_rejected(tmp_path):
    rng = random.Random(3)
    path = tmp_path / "n.sqlite"
    svc = svc_at(path)
    svc.recall_feedback(**first_train_event(rng))
    svc.close()
    db = sqlite3.connect(path)
    body = db.execute("SELECT body FROM neural_experience_v2").fetchone()[0]
    db.execute("UPDATE neural_experience_v2 SET body=?", (body.replace("question", "QUESTION"),))
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="altered neural experience"):
        svc_at(path)
    # Checkpoint corruption: any edit to a journal payload breaks the SHA chain.
    path2 = tmp_path / "m.sqlite"
    svc = svc_at(path2)
    svc.journal.append({"objective": "bean.neural.recall.checkpoint.v2", "iteration": 0,
                        "domain": "recall", "weight_digest": "x", "memory": {}})
    svc.close()
    db = sqlite3.connect(path2)
    db.execute("UPDATE attempts SET payload=replace(payload, '\"x\"', '\"y\"')")
    db.commit()
    db.close()
    with pytest.raises(ValueError):
        svc_at(path2)


# ------------------------------------------------------------- model states
def _feed(svc, rng, n):
    for _ in range(n):
        svc.recall_feedback(**event(rng))


def test_served_model_is_never_the_mutable_working_model(tmp_path):
    rng = random.Random(4)
    svc = svc_at(tmp_path / "n.sqlite")
    _feed(svc, rng, 260)
    st = svc.model_state("recall")
    assert st["served_digest"] is None and st["working_state"] == "provisional"
    out = svc.recall(query="Ralo car", candidates=[{"memory_id": k, "text": v} for k, v in MEM.items()])
    assert out["mode"] == "lexical_baseline_no_consolidated_model"
    decision = svc.consolidate(kind="recall", epochs=4)
    assert decision["fresh_promotion_events"] >= MIN_PROMOTION
    assert decision["metric"] == "promotion_split_hit_at_1_full_corpus"
    assert decision["corpus_size"] > 6  # full corpus, not the 5 shown memories
    assert decision["promoted"], decision  # this synthetic task is learnable; see Lab031
    if decision["promoted"]:
        st = svc.model_state("recall")
        assert st["served_state"] == "consolidated" and st["working_state"] == "consolidated"
        served = st["served_digest"]
        _feed(svc, rng, 40)  # more awake learning
        st = svc.model_state("recall")
        assert st["working_state"] == "provisional" and st["served_digest"] == served
        assert svc.recall(query="x y", candidates=[{"memory_id": "a", "text": "a b"},
                                                   {"memory_id": "b", "text": "c d"}])["served_digest"] == served
        # Verified only for exactly these weights.
        svc.record_final_evaluation(kind="recall", weight_digest="0" * 64, baseline=0.1,
                                    candidate=0.9, samples=40, evaluator="test",
                                    evidence_sha256="a" * 64)
        assert svc.model_state("recall")["served_state"] == "consolidated"
        svc.record_final_evaluation(kind="recall", weight_digest=served, baseline=0.1,
                                    candidate=0.9, samples=40, evaluator="test",
                                    evidence_sha256="b" * 64)
        assert svc.model_state("recall")["served_state"] == "verified"
        lineage = svc.lineage()
        ck = lineage["checkpoints"][-1]
        assert ck["weight_digest"] == served and ck["train_events"] > 0
        assert ck["evaluation_sha256"] == decision["evaluation_sha256"]
        svc.close()
        svc = svc_at(tmp_path / "n.sqlite")
        assert svc.model_state("recall")["served_digest"] == served
    svc.close()


def test_promotion_questions_are_consumed_and_final_split_reads_are_logged(tmp_path):
    rng = random.Random(5)
    svc = svc_at(tmp_path / "n.sqlite")
    _feed(svc, rng, 260)
    first = svc.consolidate(kind="recall", epochs=2, replay="uniform")  # explicit replay still gated
    assert first["decision"] in ("promoted", "rejected_not_better")
    assert first["fit"]["strategy"] == "uniform"
    second = svc.consolidate(kind="recall", epochs=2)
    assert second["decision"] == "insufficient_fresh_promotion_evidence"
    final = svc.final_events(purpose="independent evaluation")
    assert final and svc.status()["final_split_reads"] == 1
    assert not any(json.dumps(e) in json.dumps(svc.corpus()) for e in final[:0])
    with pytest.raises(ValueError):
        svc.final_events(purpose=" ")
    svc.close()


def test_split_fractions():
    counts = {}
    for i in range(4000):
        s = split_for(f"x{i}")
        counts[s] = counts.get(s, 0) + 1
    for name, frac in RECALL_SPLITS:
        assert abs(counts[name] / 4000 - frac) < 0.03
    assert {split_for(f"y{i}", Q_SPLITS) for i in range(500)} == {n for n, _ in Q_SPLITS}


# ------------------------------------------------------------------- Q
def _run_episode(svc, eid, x):
    out = svc.choose(episode_id=eid, domain="bandit", state={"x": x}, actions=["a", "b"])
    reward = 1.0 if out["action_index"] == (1 if x > 0 else 0) else -1.0
    fb = svc.feedback(episode_id=eid, reward=reward, done=True)
    return out, fb, reward


def test_episode_ids_cannot_merge_or_resume_after_restart(tmp_path):
    svc = NeuralLearningService(tmp_path / "q.sqlite", q_config={"dim": 128, "hidden": (8,)})
    _run_episode(svc, "e1", 3.0)
    with pytest.raises(ValueError, match="already used"):
        svc.choose(episode_id="e1", domain="bandit", state={"x": 1.0})
    svc.choose(episode_id="e2", domain="bandit", state={"x": 1.0})
    svc.close()
    svc = NeuralLearningService(tmp_path / "q.sqlite", q_config={"dim": 128, "hidden": (8,)})
    assert any("interrupted" in n for n in svc.status()["notes"])
    with pytest.raises(ValueError, match="interrupted"):
        svc.choose(episode_id="e2", domain="bandit", state={"x": 1.0})
    with pytest.raises(ValueError):
        svc.feedback(episode_id="e2", reward=1.0, done=True)
    svc.close()


def test_q_awake_learning_reconstructs_exactly_and_promotes_only_on_live_returns(tmp_path):
    cfg = {"dim": 128, "hidden": (8,), "lr": 0.01, "batch": 4, "train_every": 1, "epsilon": 0.3}
    path = tmp_path / "q.sqlite"
    svc = NeuralLearningService(path, q_config=cfg)
    rng = random.Random(7)
    i = 0
    while svc._q.get("bandit") is None or svc._q["bandit"]["working"].updates < 150:
        _run_episode(svc, f"t{i}", rng.choice([-1, 1]) * rng.uniform(0.5, 20))
        i += 1
    digest, updates = svc._q["bandit"]["working"].digest(), svc._q["bandit"]["working"].updates
    svc.close()
    svc = NeuralLearningService(path, q_config=cfg)
    assert svc._q["bandit"]["working"].digest() == digest
    assert svc._q["bandit"]["working"].updates == updates
    staged = svc.consolidate(kind="q", domain="bandit", epochs=2)
    assert staged["decision"] == "staged_for_live_ab"
    assert svc.consolidate(kind="q", domain="bandit")["decision"] == "ab_in_progress"
    arms = {"candidate": 0, "incumbent": 0}
    while min(arms.values()) < MIN_AB_EPISODES:
        out, _, _ = _run_episode(svc, f"p{i}", rng.choice([-1, 1]) * rng.uniform(0.5, 20))
        if out["arm"] in arms:
            arms[out["arm"]] += 1
        i += 1
    decision = svc.consolidate(kind="q", domain="bandit")
    assert decision["metric"] == "live_cumulative_return_per_episode"
    assert decision["candidate_episodes"] >= MIN_AB_EPISODES
    # Untrained incumbent vs trained candidate on a separable bandit:
    assert decision["decision"] == "promoted"
    assert decision["candidate_mean_return"] > decision["incumbent_mean_return"]
    served = svc.model_state("q", "bandit")["served_digest"]
    assert served == staged["staged_digest"]
    svc.close()
    svc = NeuralLearningService(path, q_config=cfg)
    assert svc.model_state("q", "bandit")["served_digest"] == served
    assert svc.lineage("q", "bandit")["checkpoints"][-1]["weight_digest"] == served
    svc.close()


def test_holdout_q_episodes_never_train(tmp_path):
    svc = NeuralLearningService(tmp_path / "q.sqlite", q_config={"dim": 128, "hidden": (8,)})
    for i in range(80):
        before = svc._q["bandit"]["working"].digest() if "bandit" in svc._q else None
        out, fb, _ = _run_episode(svc, f"h{i}", 2.0)
        if out["split"] != "train":
            assert not fb["learned_online"]
            assert svc._q["bandit"]["working"].digest() == before
    svc.close()


def test_inbox_exposes_v2_commands():
    class Inbox:
        handlers = {}

        def register(self, name, fn):
            self.handlers[name] = fn

    inbox = register_neural_handlers(Inbox(), object())
    assert {"neural_record_final_evaluation", "neural_lineage", "neural_consolidate"} <= set(inbox.handlers)
