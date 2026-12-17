"""Brain 0.13 pending fixes (from the session that ended in a patch-only package):
classifier phrases and hypothesis promotion that actually persists, with evidence links."""
import sqlite3

import pytest

from bean.speculation.hypothesis_store import evidence_links, get_hypothesis
from bean.speculation.speculative_engine import SpeculativeEngine


@pytest.fixture
def engine():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return SpeculativeEngine(conn)


@pytest.mark.parametrize("text", ["It is possible the bracket flexes", "The sensor may be miscalibrated",
                                  "it's possible that the cache is stale", "Perhaps the tool drifted"])
def test_hedged_phrases_classify_as_speculation(engine, text):
    assert engine.classify_claim(text)["claim_type"] == "speculation"


def test_promotion_persists_with_evidence_and_never_grants_action_without_approval(engine):
    h = engine.create_hypothesis("s1", "Richardson extrapolation may be reliable on smooth curves")["hypothesis_id"]
    assert get_hypothesis(engine.conn, h)["action_permission"] == "forbidden_for_action"
    up = engine.promote_or_demote_hypothesis(h, evidence_level="strongly_supported",
                                             supporting=[{"source_type": "journal", "source_id": "tip1"}])
    stored = get_hypothesis(engine.conn, h)
    assert up["direction"] == "promoted" and stored["evidence_level"] == "strongly_supported"
    assert stored["action_permission"] == "requires_supervisor_review" and stored["status"] == "strengthened"
    assert len(evidence_links(engine.conn, h)) == 1 and len(stored["supporting_evidence"]) == 1
    ok = engine.promote_or_demote_hypothesis(h, supervisor_approved=True)
    assert ok["new_action_permission"] == "may_recommend" and ok["direction"] == "unchanged_level"
    down = engine.promote_or_demote_hypothesis(h, evidence_level="contradicted",
                                               contradicting=[{"source_type": "journal", "source_id": "tip2"}])
    stored = get_hypothesis(engine.conn, h)
    assert down["direction"] == "demoted" and stored["status"] == "contradicted"
    assert stored["action_permission"] == "forbidden_for_action"
    reviews = engine.conn.execute("SELECT COUNT(*) FROM speculative_reviews WHERE hypothesis_id=?", (h,)).fetchone()[0]
    assert reviews == 3


def test_compare_ranks_by_evidence(engine):
    weak = engine.create_hypothesis("s1", "A might hold")["hypothesis_id"]
    strong = engine.create_hypothesis("s1", "B might hold")["hypothesis_id"]
    dead = engine.create_hypothesis("s1", "C might hold")["hypothesis_id"]
    engine.promote_or_demote_hypothesis(strong, evidence_level="supported")
    engine.promote_or_demote_hypothesis(dead, evidence_level="contradicted")
    ranked = engine.compare_hypotheses([dead, weak, strong, "nope"])
    assert ranked["ranked_hypothesis_ids"] == [strong, weak, dead] and ranked["unknown_ids"] == ["nope"]
