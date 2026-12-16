"""Lab031: can BEAN learn to recall memories phrased differently from the question?

Fully synthetic memory store (fictional names, generic phrasing). Each memory
states a fact about a person using one phrasing variant; each question asks
about it using a DIFFERENT variant from the same paraphrase group, so the only
shared word between question and correct memory is the person's name. Other
memories share the name (other topics) or the question's wording (other people)
- the situation in which pure word overlap picks the wrong memory.

Baseline: the real production ``bean.memory.focused_recall.recall_focused_claims``
running over a real ``world_claims`` table (schema from ``bean.world.model_store``).

Learner: ``NeuralLearningService`` (awake feedback + sleep consolidation with
its own internal holdout gate), then evaluated on a SEPARATE frozen test set.

Conditions, declared before running:
* ``new_people`` - test questions about people never seen in any feedback,
  using paraphrase pairs that did occur in training. Measures transfer of
  learned associations to new memories.
* ``unseen_pairs`` - test questions whose (question word, memory word) pairing
  never occurred in training. Expected to be hard; reported as a limit test.
* Continual: learn topic set A, then topic set B. Compare A accuracy after B
  with (i) online-only sequential learning and (ii) sleep consolidation that
  replays retained A+B experience.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

from bean.memory.focused_recall import recall_focused_claims
from bean.neural.recall import LearnedRecall
from bean.neural.service import NeuralLearningService
from bean.world.model_store import CLAIMS_SCHEMA

SCHEMA = "bean.neural.lab031.recall_learning.v1"

# (paraphrase group of object words, group of relation words, value words)
TOPICS = [
    (["car", "automobile", "vehicle"], ["parked", "left", "stored"], ["lot", "garage", "street", "ramp"]),
    (["phone", "mobile", "handset"], ["number", "extension", "line"], ["4417", "2290", "7731", "5108"]),
    (["badge", "keycard", "fob"], ["access", "entry", "clearance"], ["level2", "level3", "lab", "dock"]),
    (["laptop", "notebook", "computer"], ["password", "passphrase", "login"], ["hint", "reset", "token", "vault"]),
    (["doctor", "physician", "clinician"], ["visit", "appointment", "checkup"], ["tuesday", "friday", "monday", "noon"]),
    (["dog", "puppy", "hound"], ["walker", "sitter", "minder"], ["sam", "jo", "lee", "kit"]),
    (["bike", "bicycle", "cycle"], ["locked", "chained", "secured"], ["rack", "shed", "porch", "hall"]),
    (["flight", "plane", "airline"], ["departs", "leaves", "boards"], ["gate", "terminal", "early", "late"]),
    (["rent", "lease", "tenancy"], ["due", "payable", "owed"], ["first", "fifth", "tenth", "monthly"]),
    (["gym", "fitness", "workout"], ["schedule", "routine", "plan"], ["mornings", "evenings", "weekends", "daily"]),
    (["printer", "copier", "scanner"], ["jammed", "broken", "faulty"], ["tray", "roller", "toner", "feed"]),
    (["kettle", "teapot", "boiler"], ["descaled", "cleaned", "serviced"], ["vinegar", "monthly", "weekly", "citric"]),
    (["boots", "shoes", "footwear"], ["size", "fit", "width"], ["eight", "nine", "ten", "wide"]),
    (["umbrella", "parasol", "brolly"], ["kept", "hung", "placed"], ["closet", "hook", "stand", "trunk"]),
    (["piano", "keyboard", "synth"], ["lesson", "class", "tutoring"], ["thursday", "saturday", "weekly", "online"]),
    (["passport", "visa", "travelpass"], ["expires", "lapses", "ends"], ["march", "june", "october", "soon"]),
]
QUESTION_STEMS = ["what about", "remind me", "tell me", "question regarding", "any note on"]


def people(n, rng):
    syll = ["ra", "lo", "mi", "ten", "vor", "qua", "zel", "bri", "dan", "fey", "gro", "hul",
            "ix", "jun", "kal", "mor", "nes", "op", "pell", "rux"]
    out = set()
    while len(out) < n:
        out.add((rng.choice(syll) + rng.choice(syll) + rng.choice(syll)).capitalize())
    return sorted(out)


def build_world(seed, n_people=60):
    rng = random.Random(seed)
    names = people(n_people, rng)
    memories = []  # one memory per (person, topic)
    for p in names:
        for t, (objs, rels, vals) in enumerate(TOPICS):
            oi, ri = rng.randrange(3), rng.randrange(3)
            text = f"{p} {objs[oi]} {rels[ri]} {rng.choice(vals)}"
            memories.append({"memory_id": f"m-{p}-{t}", "person": p, "topic": t,
                             "obj": oi, "rel": ri, "text": text})
    return names, memories


def question(mem, rng, *, pair=None):
    objs, rels, _ = TOPICS[mem["topic"]]
    if pair is None:
        qo = rng.choice([i for i in range(3) if i != mem["obj"]])
    else:
        qo = pair
    qr = rng.choice([i for i in range(3) if i != mem["rel"]])
    return f"{rng.choice(QUESTION_STEMS)} {mem['person']} {objs[qo]} {rels[qr]}", qo


def make_db(memories):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(CLAIMS_SCHEMA)
    for m in memories:
        conn.execute(
            "INSERT INTO world_claims(claim_id,key,content,category,source_type,confidence,"
            "source_ref,evidence,active) VALUES (?,?,?,?,?,?,?,?,1)",
            (m["memory_id"], f"synthetic.{m['person'].lower()}.topic{m['topic']}", m["text"],
             "environment", "synthetic", 0.6, "synthetic:lab031", "[]"))
    conn.commit()
    return conn


def lexical_top(conn, query, limit=6):
    return [r["claim_id"] for r in recall_focused_claims(conn, query, limit=limit)]


def eval_lexical(conn, tests):
    hits1, hits6, rr = 0, 0, 0.0
    for q, mid in tests:
        got = lexical_top(conn, q, 6)
        if got and got[0] == mid:
            hits1 += 1
        if mid in got:
            hits6 += 1
            rr += 1 / (got.index(mid) + 1)
    n = len(tests)
    return {"n": n, "hit_at_1": hits1 / n, "recall_at_6": hits6 / n, "mrr_at_6": rr / n}


def eval_learned(model, memories, tests):
    pool = [(m["memory_id"], m["text"]) for m in memories]
    hits1, hits6, rr = 0, 0, 0.0
    for q, mid in tests:
        got = [r["memory_id"] for r in model.rank(q, pool, limit=6)]
        if got[0] == mid:
            hits1 += 1
        if mid in got:
            hits6 += 1
            rr += 1 / (got.index(mid) + 1)
    n = len(tests)
    return {"n": n, "hit_at_1": hits1 / n, "recall_at_6": hits6 / n, "mrr_at_6": rr / n}


def eval_idf(memories, tests):
    """Non-learned ablation: rank by IDF-weighted word overlap only."""
    ref = LearnedRecall(seed=0)
    ref.observe_corpus(m["text"] for m in memories)
    hits1, hits6, rr = 0, 0, 0.0
    for q, mid in tests:
        got = [m["memory_id"] for m in sorted(memories, key=lambda m: (
            -ref.idf_overlap(q, m["text"]), m["memory_id"]))[:6]]
        hits1 += got[0] == mid
        if mid in got:
            hits6 += 1
            rr += 1 / (got.index(mid) + 1)
    n = len(tests)
    return {"n": n, "hit_at_1": hits1 / n, "recall_at_6": hits6 / n, "mrr_at_6": rr / n}


def paired_ci(a_hits, b_hits, seed=1729):
    diffs = [b - a for a, b in zip(a_hits, b_hits)]
    rng = random.Random(seed)
    boots = sorted(statistics.mean(diffs[rng.randrange(len(diffs))] for _ in diffs)
                   for _ in range(2000))
    return {"mean_hit_at_1_gain": statistics.mean(diffs),
            "paired_bootstrap_95pct_ci": [boots[50], boots[1950]]}


def per_case(conn, model, memories, tests):
    pool = [(m["memory_id"], m["text"]) for m in memories]
    lex, lrn = [], []
    for q, mid in tests:
        g = lexical_top(conn, q, 1)
        lex.append(int(bool(g) and g[0] == mid))
        lrn.append(int(model.rank(q, pool, limit=1)[0]["memory_id"] == mid))
    return lex, lrn


def feedback_event(conn, memories_by_id, q, mid, rng, learner=None):
    """What BEAN showed - lexical top 2, its own learned top 2, 2 random
    exploration memories (mirrors ``NeuralLearningService.recall(explore=4)``)
    - plus the memory the host says actually answered the question."""
    shown_ids = lexical_top(conn, q, 2)
    if learner is not None:
        pool = [(i, m["text"]) for i, m in memories_by_id.items()]
        for r in learner.rank(q, pool, limit=6):
            if len(shown_ids) >= 4:
                break
            if r["memory_id"] not in shown_ids:
                shown_ids.append(r["memory_id"])
    rest = [i for i in memories_by_id if i not in shown_ids and i != mid]
    shown_ids += rng.sample(rest, 2)
    if mid not in shown_ids:
        shown_ids = shown_ids[:6] + [mid]
    while len(shown_ids) < 2:
        extra = rng.choice(list(memories_by_id))
        if extra not in shown_ids:
            shown_ids.append(extra)
    rng.shuffle(shown_ids)
    return {"query": q, "shown": [{"memory_id": i, "text": memories_by_id[i]["text"]} for i in shown_ids],
            "helpful": [mid]}


def run(seed, n_feedback, out_dir):
    rng = random.Random(seed)
    names, memories = build_world(seed)
    by_id = {m["memory_id"]: m for m in memories}
    conn = make_db(memories)
    train_people, test_people = names[:40], names[40:]
    train_mem = [m for m in memories if m["person"] in train_people]
    # Paraphrase pairs used in training: per topic, memory variant -> question
    # variant mapping restricted to a "seen" subset so the unseen-pair test
    # condition exists. Seen: (q, m) with (q - m) % 3 == 1; unseen: == 2.
    def seen_pair(m):
        return (m["obj"] + 1) % 3

    def unseen_pair(m):
        return (m["obj"] + 2) % 3

    train_specs = []
    for _ in range(n_feedback):
        m = rng.choice(train_mem)
        q, _ = question(m, rng, pair=seen_pair(m))
        train_specs.append((q, m["memory_id"]))
    train_by_id = {m["memory_id"]: m for m in train_mem}
    test_mem = [m for m in memories if m["person"] in test_people]
    trng = random.Random(seed + 7777)
    sample = trng.sample(test_mem, 240)
    tests_seen = [(question(m, trng, pair=seen_pair(m))[0], m["memory_id"]) for m in sample]
    tests_unseen = [(question(m, trng, pair=unseen_pair(m))[0], m["memory_id"]) for m in sample]

    with tempfile.TemporaryDirectory() as tmp:
        svc = NeuralLearningService(Path(tmp) / "neural.sqlite", seed=seed)
        curve = []
        marks = sorted({x for x in (50, 100, 200, 400, 800, n_feedback) if x <= n_feedback})
        started = time.time()
        for i, (q, mid) in enumerate(train_specs, 1):
            # Only memories of training people are candidates during training.
            ev = feedback_event(conn, train_by_id, q, mid, rng, svc._recall_working)
            svc.recall_feedback(**ev)
            if i in marks:
                curve.append({"feedback_events": i,
                              "working_new_people": eval_learned(svc._recall_working, memories, tests_seen[:120])})
        awake_seconds = time.time() - started
        before_sleep = eval_learned(svc._recall_working, memories, tests_seen)
        sleep = svc.consolidate(kind="recall", epochs=6)
        promoted = svc._recall_promoted is not None
        model = svc._recall_working
        status = svc.status()
        svc.close()
        # Restart: promoted model must reload bit-identically.
        svc2 = NeuralLearningService(Path(tmp) / "neural.sqlite", seed=seed)
        restart_identical = (promoted and svc2._recall_working.to_state() == model.to_state())
        svc2.close()

    results = {
        "working_before_sleep_new_people": before_sleep,
        "lexical_new_people": eval_lexical(conn, tests_seen),
        "idf_unlearned_new_people": eval_idf(memories, tests_seen),
        "idf_unlearned_unseen_pairs": eval_idf(memories, tests_unseen),
        "learned_new_people": eval_learned(model, memories, tests_seen),
        "lexical_unseen_pairs": eval_lexical(conn, tests_unseen),
        "learned_unseen_pairs": eval_learned(model, memories, tests_unseen),
    }
    lex_c, lrn_c = per_case(conn, model, memories, tests_seen)
    lex_u, lrn_u = per_case(conn, model, memories, tests_unseen)
    return {"schema": SCHEMA, "seed": seed, "feedback_events": n_feedback,
            "memories": len(memories), "train_people": len(train_people),
            "test_people": len(test_people), "awake_seconds": round(awake_seconds, 2),
            "sleep_consolidation": sleep, "promoted": promoted,
            "restart_identical": restart_identical, "service_status": status,
            "curve": curve, "results": results,
            "paired_new_people": paired_ci(lex_c, lrn_c),
            "paired_unseen_pairs": paired_ci(lex_u, lrn_u),
            "per_case": {"new_people": {"lexical": lex_c, "learned": lrn_c},
                         "unseen_pairs": {"lexical": lex_u, "learned": lrn_u}},
            "test_sha256": hashlib.sha256(json.dumps([tests_seen, tests_unseen]).encode()).hexdigest()}


def continual(seed, n_each):
    """Topic set A then topic set B: does learning B erase A?"""
    rng = random.Random(seed + 31)
    names, memories = build_world(seed)
    by_id = {m["memory_id"]: m for m in memories}
    conn = make_db(memories)
    train_people, test_people = names[:40], names[40:]
    half = len(TOPICS) // 2

    train_by_id = {i: m for i, m in by_id.items() if m["person"] in train_people}

    def events(topics, n, learner):
        """Feedback collected while ``learner`` learns online (its own
        suggestions are shown), so A- and B-phase data are realistic."""
        pool = [m for m in memories if m["person"] in train_people and m["topic"] in topics]
        out = []
        for _ in range(n):
            m = rng.choice(pool)
            q, _ = question(m, rng, pair=(m["obj"] + 1) % 3)
            e = feedback_event(conn, train_by_id, q, m["memory_id"], rng, learner)
            learner.train_pairs(LearnedRecall.pairs_from_feedback(e))
            out.append(e)
        return out

    def tests(topics):
        trng = random.Random(seed + 991 + topics[0])
        pool = [m for m in memories if m["person"] in test_people and m["topic"] in topics]
        return [(question(m, trng, pair=(m["obj"] + 1) % 3)[0], m["memory_id"])
                for m in trng.sample(pool, 120)]

    A, B = list(range(half)), list(range(half, len(TOPICS)))
    test_a, test_b = tests(A), tests(B)
    pairs = LearnedRecall.pairs_from_feedback
    # (i) online sequential, no replay: learn A, then B.
    online = LearnedRecall(seed=seed)
    ev_a = events(A, n_each, online)
    a_after_a = eval_learned(online, memories, test_a)
    snapshot_after_a = online.to_state(include_optimizer=True)
    ev_b = events(B, n_each, online)
    a_after_b_online = eval_learned(online, memories, test_a)
    b_after_b_online = eval_learned(online, memories, test_b)
    # (ii) from the identical end-of-A model, learn the SAME B events, then
    # sleep: replay all retained A+B experience.
    replay = LearnedRecall.from_state(snapshot_after_a, seed=seed)
    for e in ev_b:
        replay.train_pairs(pairs(e))
    fit = replay.fit(ev_a + ev_b, max_epochs=6)
    return {"seed": seed, "events_per_phase": n_each,
            "lexical_A": eval_lexical(conn, test_a), "lexical_B": eval_lexical(conn, test_b),
            "A_after_learning_A": a_after_a,
            "A_after_B_online_no_replay": a_after_b_online,
            "B_after_B_online_no_replay": b_after_b_online,
            "sleep_fit": fit,
            "A_after_B_sleep_replay": eval_learned(replay, memories, test_a),
            "B_after_B_sleep_replay": eval_learned(replay, memories, test_b)}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="experiments/neural_learning/evidence/lab031")
    p.add_argument("--feedback", type=int, default=800)
    p.add_argument("--seeds", default="1,2,3")
    a = p.parse_args(argv)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    for s in map(int, a.seeds.split(",")):
        r = run(s, a.feedback, out)
        (out / f"recall-seed{s}.json").write_text(json.dumps(r, sort_keys=True) + "\n")
        print("recall", s, r["promoted"], r["sleep_consolidation"]["decision"],
              json.dumps(r["results"]), flush=True)
        c = continual(s, a.feedback // 2)
        (out / f"continual-seed{s}.json").write_text(json.dumps(c, sort_keys=True) + "\n")
        print("continual", s, json.dumps({k: v["hit_at_1"] for k, v in c.items()
                                          if isinstance(v, dict) and "hit_at_1" in v}), flush=True)


if __name__ == "__main__":
    sys.exit(main())
