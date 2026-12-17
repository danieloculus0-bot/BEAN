"""MethodSelector: prediction before action, measured updates, restart, idempotency, revision."""
import random

from bean.learning.method_selection import ASK, MethodSelector
from bean.memory.store import get_store, init_store

COSTS = {"cheap": 0.0, "costly": 6.0, ASK: None}


def _feed(sel, n, *, rule, family="f", start=0, seed=0):
    rng = random.Random(seed)
    for i in range(n):
        ctx = {"easy": i % 2}
        m, plan = sel.choose(ctx, COSTS, family=family, explore=True)
        ok = None if m == ASK else rule(m, ctx, rng)
        cost = {"cheap": 1.0, "costly": 7.0, ASK: 1.0}[m]
        reward = -cost if ok is None else (10.0 if ok else -20.0) - cost
        sel.record(trial_id=f"{family}-{start + i}", context=ctx, method=m, family=family,
                   correct=ok, cost=cost, reward=reward, predicted=plan)


def rule(m, ctx, rng):
    # cheap works only on easy contexts; costly always works
    return True if m == "costly" else bool(ctx["easy"])


def test_learns_simpler_method_where_it_suffices_and_costly_where_needed(tmp_path):
    sel = MethodSelector(tmp_path / "s.sqlite", court=False)
    _feed(sel, 200, rule=rule)
    assert sel.predict({"easy": 1}, COSTS, "f")["best"] == "cheap"
    assert sel.predict({"easy": 0}, COSTS, "f")["best"] == "costly"
    rep = sel.report()["methods"]
    assert rep["cheap"]["failure_contexts"] == [{"easy": 0}]
    assert rep["costly"]["accuracy"] == 1.0
    sel.close()


def test_asks_when_nothing_works(tmp_path):
    sel = MethodSelector(tmp_path / "s.sqlite", court=False)
    _feed(sel, 150, rule=lambda m, c, r: False)
    assert sel.predict({"easy": 1}, COSTS, "f")["best"] == ASK


def test_restart_rebuilds_identical_record_and_duplicates_never_count(tmp_path):
    sel = MethodSelector(tmp_path / "s.sqlite", court=False)
    _feed(sel, 60, rule=rule)
    digest = sel.digest()
    again = sel.record(trial_id="f-0", context={"easy": 0}, method="cheap", family="f",
                       correct=True, cost=1.0, reward=9.0)
    assert again["duplicate"] and sel.digest() == digest
    sel.close()
    reopened = MethodSelector(tmp_path / "s.sqlite", court=False)
    assert reopened.digest() == digest
    reopened.close()


def test_new_family_borrows_context_then_is_revised_by_its_own_evidence(tmp_path):
    init_store(str(tmp_path / "bean.sqlite"))
    sel = MethodSelector(tmp_path / "s.sqlite", court=True)
    _feed(sel, 200, rule=rule)
    # In family g, "cheap" fails even on easy contexts (cf. undeclared CAD holes).
    assert sel.predict({"easy": 1}, COSTS, "g")["best"] == "cheap"  # borrowed from familiar contexts
    _feed(sel, 80, rule=lambda m, c, r: m == "costly", family="g", start=1000, seed=1)
    assert sel.predict({"easy": 1}, COSTS, "g")["best"] == "costly"
    assert sel.predict({"easy": 1}, COSTS, "f")["best"] == "cheap"  # family f unaffected
    assert ["cheap", "g"] in sel.report()["conflicts"]
    sel.close()
    get_store().close()
