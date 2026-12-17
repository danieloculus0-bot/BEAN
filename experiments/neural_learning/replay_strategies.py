"""Lab032: which sleep-consolidation replay strategy makes BEAN learn best?

Continual setting on the Lab031 synthetic memory world (fictional people):
phase A feedback on topic set A, sleep, phase B feedback on topic set B, sleep.
10% of feedback labels are deliberately wrong (contradictory evidence).

Every strategy receives the IDENTICAL feedback events in the identical order
(generated once per seed by a reference awake learner that shows its own
suggestions plus random exploration), and the same awake online updates.
Only what happens during sleep differs:

  awake        no sleep consolidation (awake learning alone)
  recent       uniform replay of the current phase only (no historical replay)
  uniform      uniform replay of all retained history (A + B)
  prioritized  history sampled by current loss
  failures     history: current failures and contradicting labels, twice
  uncertainty  history sampled by low margin x usefulness
  anchored     uniform history + penalty against moving established weights

Early stopping uses a separate dev set (never the tests). Final tests are
full-store (960 memories) on never-seen people: topic set A (retention),
topic set B (acquisition), novel question wording, and untaught word pairs.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recall_learning import (TOPICS, build_world, eval_learned, eval_lexical,  # noqa: E402
                             feedback_event, make_db)
from bean.neural.recall import LearnedRecall

SCHEMA = "bean.neural.lab032.replay_strategies.v1"
STRATEGIES = ("awake", "recent", "uniform", "prioritized", "failures", "uncertainty", "anchored")
TRAIN_STEMS = ["what about", "remind me", "tell me", "question regarding", "any note on"]
NOVEL_STEMS = ["could you check", "lookup for", "status of", "details on"]


def ask(mem, rng, *, pair, stems):
    objs, rels, _ = TOPICS[mem["topic"]]
    qr = rng.choice([i for i in range(3) if i != mem["rel"]])
    return f"{rng.choice(stems)} {mem['person']} {objs[pair]} {rels[qr]}"


def make_data(seed, n_each, n_test, noise, dev_people="train"):
    rng = random.Random(f"lab032:{seed}")
    names, memories = build_world(seed)
    by_id = {m["memory_id"]: m for m in memories}
    conn = make_db(memories)
    # dev_people="train": dev questions about training people (in-distribution).
    # dev_people="heldout": dev questions about 8 people who appear in no
    # training feedback and are not test people (entity-disjoint development).
    if dev_people == "heldout":
        train_people, dev_people_set, test_people = set(names[:32]), set(names[32:40]), set(names[40:])
    else:
        train_people, test_people = set(names[:40]), set(names[40:])
        dev_people_set = train_people
    train_by_id = {i: m for i, m in by_id.items() if m["person"] in train_people}
    half = len(TOPICS) // 2
    A, B = set(range(half)), set(range(half, len(TOPICS)))
    seen = lambda m: (m["obj"] + 1) % 3      # noqa: E731  taught pairing
    unseen = lambda m: (m["obj"] + 2) % 3    # noqa: E731  never taught
    reference = LearnedRecall(seed=seed)

    def phase(topics, n, tag):
        pool = [m for m in memories if m["person"] in train_people and m["topic"] in topics]
        out = []
        for i in range(n):
            m = rng.choice(pool)
            e = feedback_event(conn, train_by_id, ask(m, rng, pair=seen(m), stems=TRAIN_STEMS),
                               m["memory_id"], rng, reference)
            if rng.random() < noise:  # contradictory evidence: a wrong memory labelled helpful
                wrong = [c["memory_id"] for c in e["shown"] if c["memory_id"] != m["memory_id"]]
                e = {**e, "helpful": [rng.choice(wrong)], "noisy_label": True}
            reference.train_pairs(LearnedRecall.pairs_from_feedback(e), seed=f"{tag}:{i}")
            out.append(e)
        return out

    dev_by_id = {i: m for i, m in by_id.items() if m["person"] in dev_people_set}

    def dev(topics, n):
        pool = [m for m in memories if m["person"] in dev_people_set and m["topic"] in topics]
        drng = random.Random(f"dev:{seed}:{min(topics)}")
        return [feedback_event(conn, dev_by_id, ask(m, drng, pair=seen(m), stems=TRAIN_STEMS),
                               m["memory_id"], drng, None) for m in drng.sample(pool, n)]

    def tests(topics, pair, stems, tag):
        trng = random.Random(f"test:{seed}:{tag}")
        pool = [m for m in memories if m["person"] in test_people and m["topic"] in topics]
        return [(ask(m, trng, pair=pair(m), stems=stems), m["memory_id"])
                for m in trng.sample(pool, n_test)]

    data = {
        "events_A": phase(A, n_each, "A"), "events_B": phase(B, n_each, "B"),
        "dev_A": dev(A, 60), "dev_B": dev(B, 60),
        "tests": {"retention_A": tests(A, seen, TRAIN_STEMS, "A"),
                  "acquisition_B": tests(B, seen, TRAIN_STEMS, "B"),
                  "novel_wording": tests(A | B, seen, NOVEL_STEMS, "N"),
                  "untaught_pairs": tests(A | B, unseen, TRAIN_STEMS, "U")},
    }
    corpus = [(i, m["text"]) for i, m in {**train_by_id, **dev_by_id}.items()]
    return data, memories, conn, corpus


def strip(e):
    return {k: v for k, v in e.items() if k != "noisy_label"}


def run_strategy(strategy, seed, data, memories, corpus, anchor=0.05):
    model = LearnedRecall(seed=seed)
    sleeps = []
    for phase, events, dev, history in (
            ("A", data["events_A"], data["dev_A"], data["events_A"]),
            ("B", data["events_B"], data["dev_A"] + data["dev_B"], data["events_A"] + data["events_B"])):
        for i, e in enumerate(events):
            model.train_pairs(LearnedRecall.pairs_from_feedback(e), seed=f"{phase}:{i}")
        if strategy != "awake":
            replay = events if strategy == "recent" else history
            fit = model.fit([strip(e) for e in replay], dev_events=dev, corpus=corpus,
                            strategy="uniform" if strategy == "recent" else strategy,
                            anchor=anchor, seed=f"{seed}:{phase}", max_epochs=5)
            sleeps.append({k: fit.get(k) for k in ("best_epoch", "epochs_run", "contradicting_events")})
        if phase == "A":
            after_A = eval_learned(model, memories, data["tests"]["retention_A"])["hit_at_1"]
    final = {name: eval_learned(model, memories, t) for name, t in data["tests"].items()}
    return {"strategy": strategy, "after_A_retention_hit_at_1": after_A, "final": final,
            "sleeps": sleeps, "weight_digest": model.digest(), "gradient_updates": model.updates}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default="1,2,3,4,5")
    p.add_argument("--each", type=int, default=500)
    p.add_argument("--tests", type=int, default=100)
    p.add_argument("--noise", type=float, default=0.10)
    p.add_argument("--dev-people", choices=("train", "heldout"), default="train")
    p.add_argument("--strategies", default=",".join(STRATEGIES))
    p.add_argument("--output", default="experiments/neural_learning/evidence/lab032")
    a = p.parse_args(argv)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    for seed in map(int, a.seeds.split(",")):
        target = out / f"seed{seed}.json"
        if target.exists():
            continue
        t0 = time.time()
        data, memories, conn, corpus = make_data(seed, a.each, a.tests, a.noise, a.dev_people)
        record = {"schema": SCHEMA, "seed": seed, "events_per_phase": a.each, "label_noise": a.noise,
                  "dev_people": a.dev_people,
                  "noisy_labels": sum(e.get("noisy_label", False) for e in data["events_A"] + data["events_B"]),
                  "lexical": {n: eval_lexical(conn, t) for n, t in data["tests"].items()},
                  "strategies": {}}
        for s in a.strategies.split(","):
            record["strategies"][s] = run_strategy(s, seed, data, memories, corpus)
            print(seed, s, {k: round(v["hit_at_1"], 3) for k, v in record["strategies"][s]["final"].items()},
                  flush=True)
        record["seconds"] = round(time.time() - t0, 1)
        target.write_text(json.dumps(record, sort_keys=True) + "\n")


if __name__ == "__main__":
    sys.exit(main())
