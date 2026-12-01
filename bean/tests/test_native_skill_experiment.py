"""Native BEAN goal-to-skill learning, controlled synthetic integration tests."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from bean.cognition.goal_state import ActionType, GoalStateEngine
from bean.memory.store import _local, get_store, init_store
from bean.memory.identity import bootstrap_identity
from bean.memory.session import begin_session
from bean.runtime.goal_cycle import GoalCycle
from bean.runtime.native_skill_experiment import (
    load_skill_catalog, make_native_skill_experiment,
    propose_skill_from_curiosity)


GOOD = "def double(value):\n    return value * 2\n"
OVERFIT = "def double(value):\n    return value * 2 if 0 <= value <= 3 else 0\n"


class Model:
    def __init__(self, code=GOOD):
        self.code = code
        self.calls = []

    def complete(self, prompt, context):
        self.calls.append((prompt, context))
        return {
            "ok": True, "raw_text": self.code,
            "model_name": "synthetic-writer",
            "adapter_name": "synthetic_fixture",
            "provider_response_id": "fixture-only"}


class Core:
    def __init__(self, model):
        self.model = model


def make_project(root, cases):
    (root / "tests").mkdir(parents=True)
    (root / "bean" / "skills").mkdir(parents=True)
    (root / "bean" / "__init__.py").write_text("")
    (root / "bean" / "skills" / "__init__.py").write_text("")
    body = "\n".join(
        f"    def test_case_{index}(self):\n"
        f"        self.assertEqual(double({value}), {answer})"
        for index, (value, answer) in enumerate(cases))
    (root / "tests" / "test_double.py").write_text(
        "import unittest\n"
        "from bean.skills.double import double\n"
        "class DoubleChecks(unittest.TestCase):\n" + body + "\n")
    return root


@pytest.fixture
def world(tmp_path):
    if getattr(_local, "conn", None) is not None:
        _local.conn.close()
        _local.conn = None
    init_store(str(tmp_path / "bean_core.sqlite"))
    bootstrap_identity()
    session = begin_session()
    make_project(tmp_path / "training", [(2, 4), (3, 6)])
    make_project(tmp_path / "holdout", [(7, 14), (-3, -6)])
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({
        "schema": "bean.native_skill_catalog.v1",
        "skills": [{
            "skill_id": "double", "name": "double",
            "objective": "Implement a reusable doubling function for signed integers",
            "training_project": "training", "holdout_project": "holdout"}]}))
    yield tmp_path, session, path
    get_store().close()
    _local.conn = None


def handler(tmp_path, path, model, fallback=None):
    return make_native_skill_experiment(
        Core(model), catalog=load_skill_catalog(path),
        journal_path=tmp_path / "skill_journal.sqlite",
        output=tmp_path / "skill_artifacts",
        attempts=2, fallback=fallback)


def question(skill_id="double"):
    return {
        "id": 17, "question": "Can BEAN develop a reusable doubling skill?",
        "context": {"schema": "bean.cognition.skill_question.v1",
                    "skill_id": skill_id}}


def test_curiosity_proposes_executes_and_persists_real_skill_without_replay(world):
    root, session, path = world
    proposal = GoalStateEngine().propose(session, [], [question()])[0]
    assert proposal.action_type == ActionType.RUN_EXPERIMENT
    assert proposal.action_detail["capability"] == "native_skill_incubator"
    model = Model()
    cycle = GoalCycle({"run_experiment": handler(root, path, model)})
    receipt = cycle.poll_due()[0]
    assert receipt["status"] == "success"
    observed = json.loads(cycle.history()[0]["result_json"])
    assert observed["skill_promotion_ready"] is True
    assert observed["created_executable_code"] is True
    assert observed["author_model"] == "synthetic-writer"
    assert observed["independent_outcome_verified"] is False
    assert observed["model_weights_trained"] is False
    assert observed["installed_into_core"] is False
    assert len(model.calls) == 1
    assert "7, 14" not in model.calls[0][0]
    assert "(-3, -6)" not in model.calls[0][0]
    accepted = list((root / "skill_artifacts/validated").glob("*/bean/skills/double.py"))
    assert len(accepted) == 1 and accepted[0].read_text() == GOOD
    restarted = GoalCycle({"run_experiment": handler(root, path, Model())})
    assert restarted.recover_interrupted() == 0
    assert restarted.poll_due() == []
    assert GoalStateEngine().propose(begin_session(), [], [question()]) == []
    assert len(restarted.history()) == 1


def test_native_goalcycle_retains_verified_source_across_fresh_process(world):
    root, session, path = world
    GoalStateEngine().propose(session, [], [question()])
    cycle = GoalCycle({"run_experiment": handler(root, path, Model())})
    assert cycle.poll_due()[0]["status"] == "success"
    receipt = json.loads(cycle.history()[0]["result_json"])
    assert receipt["retained_skill_sha256"] == receipt["candidate_sha256"]
    assert receipt["retained_skill"]["installed_into_core"] is False
    db = root / "verified_skills.sqlite"
    assert db.is_file()
    code = (
        "import hashlib,sys;"
        "from bean.optimization.skill_incubator import retrieve_verified_skill;"
        "source=retrieve_verified_skill(sys.argv[1],name='double',objective=sys.argv[2]);"
        "print(hashlib.sha256(source.encode()).hexdigest())"
    )
    fresh = subprocess.run(
        [sys.executable, "-c", code, str(db), receipt["objective_sha256"]],
        check=True, capture_output=True, text=True)
    assert fresh.stdout.strip() == receipt["candidate_sha256"]



def test_retained_skill_executes_on_distinct_fresh_process_task(world):
    from bean.optimization.skill_incubator import evaluate_retained_skill
    root, session, path = world
    GoalStateEngine().propose(session, [], [question()])
    cycle = GoalCycle({"run_experiment": handler(root, path, Model())})
    assert cycle.poll_due()[0]["status"] == "success"
    receipt = json.loads(cycle.history()[0]["result_json"])
    # A third host-authored task family fixture is not supplied to the model.
    new_task = make_project(root / "later_task", [(11, 22), (-9, -18)])
    result = evaluate_retained_skill(
        root / "verified_skills.sqlite", name="double",
        objective=receipt["objective_sha256"], evaluation_project=new_task)
    assert result["fresh_process"] is True
    assert result["passed"] is True, result
    assert result["source_sha256"] == receipt["candidate_sha256"]
    # A fresh interpreter must also expose negative transfer on an incompatible task.
    incompatible = make_project(root / "negative_task", [(11, 23)])
    negative = evaluate_retained_skill(
        root / "verified_skills.sqlite", name="double",
        objective=receipt["objective_sha256"], evaluation_project=incompatible)
    assert negative["status"] == "failed"
    assert negative["passed"] is False



def test_unseen_skill_id_is_never_executed(world):
    root, session, path = world
    model = Model()
    action = handler(root, path, model)
    assert action({"action_detail": {
        "capability": "native_skill_incubator",
        "skill_id": "not_in_catalog"}})["reason"] == "skill_not_in_host_catalog"
    assert model.calls == []
    assert not (root / "skill_journal.sqlite").exists()
    result = action({"action_detail": {
        "capability": "native_skill_incubator", "skill_id": "double",
        "training_project": "/tmp/forged"}})
    assert result["reason"] == "untrusted_skill_arguments"
    assert model.calls == []


def test_negative_holdout_stops_skill_creation_and_goals_do_not_repeat(world):
    root, session, path = world
    GoalStateEngine().propose(session, [], [question()])
    model = Model(OVERFIT)
    cycle = GoalCycle({"run_experiment": handler(root, path, model)})
    receipt = cycle.poll_due()[0]
    assert receipt["status"] == "n/a"
    observed = json.loads(cycle.history()[0]["result_json"])
    assert observed["incubation_status"] == "holdout_rejected"
    assert observed["skill_promotion_ready"] is False
    assert observed["created_executable_code"] is False
    assert len(model.calls) == 1
    assert cycle.poll_due() == []
    assert not list((root / "skill_artifacts").glob("validated/**/double.py"))


def test_native_reasoning_experiments_still_route_to_original_handler(world):
    root, _, path = world
    calls = []
    def fallback(goal):
        calls.append(goal)
        return {"status": "unverified", "reason": "original_native_experiment"}
    action = handler(root, path, Model(), fallback=fallback)
    req = {"action_detail": {
        "capability": "native_reason_local", "inputs": {"query": "x"}}}
    assert action(req)["reason"] == "original_native_experiment"
    assert calls == [req]


def test_bad_skill_question_is_not_executable(world):
    _, session, _ = world
    request = question("../inject")
    rows = GoalStateEngine().propose(session, [], [request])
    assert len(rows) == 1
    assert rows[0].action_type == ActionType.ASK_SUPERVISOR


def test_missing_model_abstains_without_skill_writes(world):
    root, _, path = world
    action = handler(root, path, None)
    result = action({"action_detail": {
        "capability": "native_skill_incubator", "skill_id": "double"}})
    assert result["status"] == "unverified"
    assert result["reason"] == "no_live_core_model"
    assert not (root / "skill_journal.sqlite").exists()


def test_catalog_rejects_ambiguous_or_repeated_skills(world):
    root, _, path = world
    catalog = json.loads(path.read_text())
    catalog["skills"].append(catalog["skills"][0])
    path.write_text(json.dumps(catalog))
    with pytest.raises(ValueError, match="duplicate"):
        load_skill_catalog(path)
    catalog["skills"][1]["skill_id"] = "also_double"
    catalog["skills"][1]["holdout_project"] = "training"
    path.write_text(json.dumps(catalog))
    with pytest.raises(ValueError, match="separate"):
        load_skill_catalog(path)


class ModelThatSelectsAndWrites:
    def __init__(self, question_id, skill_id="double"):
        self.question_id = question_id
        self.skill_id = skill_id
        self.calls = []

    def complete(self, prompt, context):
        self.calls.append((prompt, context))
        if "Unresolved questions:" in prompt:
            result = json.dumps({"skill_id": self.skill_id,
                                 "question_id": (self.question_id
                                                 if self.skill_id is not None
                                                 else None)})
        else:
            result = GOOD
        return {"ok": True, "raw_text": result,
                "model_name": "synthetic-dual-model",
                "adapter_name": "synthetic_fixture"}


def insert_curiosity(question):
    get_store().execute(
        "INSERT INTO curiosity (question,context,status) VALUES (?,?,?)",
        (question, "synthetic independent observation", "open"))
    get_store().commit()
    return get_store().fetchone(
        "SELECT id FROM curiosity WHERE question=?", (question,))["id"]


def test_bean_autonomously_selects_new_skill_from_own_curiosity_and_executes(world):
    root, session, path = world
    question_id = insert_curiosity(
        "How could a reusable doubling skill explain this repeated numeric pattern?")
    model = ModelThatSelectsAndWrites(question_id)
    catalog = load_skill_catalog(path)
    choice = propose_skill_from_curiosity(
        Core(model), catalog=catalog, session_uuid=session)
    assert choice["status"] == "proposed"
    assert choice["question_id"] == question_id
    assert choice["skill_id"] == "double"
    assert len(model.calls) == 1
    events = get_store().fetchall(
        "SELECT data FROM events WHERE subtype='native_skill_curiosity_choice'")
    assert len(events) == 1
    signed_choice = json.loads(events[0]["data"])
    assert signed_choice["proposal_id"] == choice["proposal_id"]
    assert len(signed_choice["selection_sha256"]) == 64
    assert signed_choice["independently_validated_choice"] is False
    assert "holdout_project" not in model.calls[0][0]
    assert "test_double.py" not in model.calls[0][0]
    cycle = GoalCycle({"run_experiment": handler(root, path, model)})
    receipt = cycle.poll_due()[0]
    assert receipt["status"] == "success"
    result = json.loads(cycle.history()[0]["result_json"])
    assert result["created_executable_code"] is True
    assert result["skill_promotion_ready"] is True
    assert len(model.calls) == 2
    # Persistent prior trial suppresses repeated model prompts and execution.
    later = propose_skill_from_curiosity(
        Core(model), catalog=catalog, session_uuid=begin_session())
    assert later["reason"] == "no_unattempted_skills"
    assert len(model.calls) == 2
    assert GoalCycle({"run_experiment": handler(root, path, model)}).poll_due() == []


def test_no_curiosity_is_an_explicit_abstention_without_model_call(world):
    _, session, path = world
    model = ModelThatSelectsAndWrites(1)
    answer = propose_skill_from_curiosity(
        Core(model), catalog=load_skill_catalog(path), session_uuid=session)
    assert answer == {"status": "n/a", "reason": "no_open_curiosity"}
    assert model.calls == []


def test_invalid_or_unrelated_model_choice_does_not_create_goals(world):
    root, session, path = world
    question_id = insert_curiosity("Could symbolic arithmetic help us reason?")
    catalog = load_skill_catalog(path)
    for fake_id in ("outside_catalog", None):
        model = ModelThatSelectsAndWrites(question_id, skill_id=fake_id)
        outcome = propose_skill_from_curiosity(
            Core(model), catalog=catalog, session_uuid=session)
        assert outcome["status"] != "proposed"
    assert get_store().fetchall(
        "SELECT * FROM cognition_goal_proposals WHERE action_type='run_experiment'") == []


def test_model_may_refuse_skill_and_preserve_curiosity(world):
    _, session, path = world
    question_id = insert_curiosity("What is the meaning of this poetry?")
    model = ModelThatSelectsAndWrites(question_id, skill_id=None)
    result = propose_skill_from_curiosity(
        Core(model), catalog=load_skill_catalog(path), session_uuid=session)
    assert result["status"] == "n/a"
    assert result["reason"] == "model_abstained"
    assert get_store().fetchall(
        "SELECT * FROM cognition_goal_proposals WHERE action_type='run_experiment'") == []


def test_known_incomplete_training_recovers_without_replaying_completed_goal(world):
    root, session, path = world
    catalog = load_skill_catalog(path)
    first = GoalStateEngine().propose(session, [], [question()])[0]
    cycle = GoalCycle({"run_experiment": handler(root, path, Model("not python @@@"))})
    assert cycle.poll_due()[0]["status"] == "n/a"
    prior = json.loads(cycle.history()[0]["result_json"])
    assert prior["incubation_status"] == "unresolved"
    model = Model()
    recovery = propose_skill_from_curiosity(
        Core(model), catalog=catalog, session_uuid=begin_session())
    assert recovery["reason"] == "resume_unfinished_skill_training"
    assert recovery["parent_proposal_id"] == first.proposal_id
    assert recovery["attempt"] == 2
    assert recovery["proposal_id"] != first.proposal_id
    resumed = GoalCycle({"run_experiment": handler(root, path, model)})
    assert resumed.poll_due()[0]["status"] == "success"
    assert len(model.calls) == 1
    assert resumed.poll_due() == []
    assert propose_skill_from_curiosity(
        Core(model), catalog=catalog, session_uuid=begin_session())["reason"] == "no_open_curiosity"


def test_independent_holdout_failure_not_retried_as_training(world):
    root, session, path = world
    catalog = load_skill_catalog(path)
    GoalStateEngine().propose(session, [], [question()])
    cycle = GoalCycle({"run_experiment": handler(root, path, Model(OVERFIT))})
    assert cycle.poll_due()[0]["status"] == "n/a"
    model = Model()
    result = propose_skill_from_curiosity(
        Core(model), catalog=catalog, session_uuid=begin_session())
    assert result["reason"] == "no_open_curiosity"
    assert model.calls == []
    assert cycle.poll_due() == []


def test_continuous_curriculum_runs_without_curiosity_or_hourly_wait(world):
    from bean.runtime.native_skill_experiment import advance_skill_curriculum
    root, session, path = world
    catalog = load_skill_catalog(path)
    model = Model()
    model.adapter_name = "synthetic_fixture"
    core = Core(model)
    cycle = GoalCycle({"run_experiment": handler(root, path, model)})
    first = advance_skill_curriculum(core, catalog=catalog, session_uuid=session)
    assert first["reason"] == "next_curriculum_skill"
    assert advance_skill_curriculum(core, catalog=catalog, session_uuid=session)["reason"] == "acquisition_already_queued"
    assert model.calls == []
    assert cycle.poll_due()[0]["status"] == "success"
    assert len(model.calls) == 1
    result = advance_skill_curriculum(core, catalog=catalog, session_uuid=begin_session())
    assert result["reason"] == "curriculum_attempts_exhausted"
    assert result["attempted_count"] == 1
    assert result["all_skills_verified"] is False
    assert cycle.poll_due() == []


def test_continuous_curriculum_advances_to_second_skill_without_idle_cycle(world):
    from bean.runtime.native_skill_experiment import advance_skill_curriculum
    root, session, path = world
    catalog = load_skill_catalog(path)
    catalog["skills"]["second"] = dict(catalog["skills"]["double"], skill_id="second", name="second")
    model = Model()
    model.adapter_name = "synthetic_fixture"
    core = Core(model)
    seen = []
    def record(goal):
        seen.append(goal["action_detail"]["skill_id"])
        return {"status": "verified"}
    cycle = GoalCycle({"run_experiment": record})
    for expected in ("double", "second"):
        result = advance_skill_curriculum(core, catalog=catalog, session_uuid=session)
        assert result["skill_id"] == expected
        assert cycle.poll_due()[0]["status"] == "success"
    assert seen == ["double", "second"]
    assert advance_skill_curriculum(core, catalog=catalog, session_uuid=begin_session())["reason"] == "curriculum_attempts_exhausted"
    assert cycle.poll_due() == []


def test_continuous_curriculum_does_not_trigger_external_paid_model(world):
    from bean.runtime.native_skill_experiment import advance_skill_curriculum
    _, session, path = world
    model = Model()
    model.adapter_name = "openai"
    # Initialize the same goal schema as the running Core before querying it.
    GoalStateEngine()
    result = advance_skill_curriculum(Core(model), catalog=load_skill_catalog(path), session_uuid=session)
    assert result["reason"] == "continuous_curriculum_requires_local_provider"
    assert model.calls == []
    assert get_store().fetchall("SELECT * FROM cognition_goal_proposals WHERE action_type='run_experiment'") == []


def test_recovered_symbolic_tools_execute_and_resume_native_plan(world):
    from bean.cognition.typed_relations import TypedRelations
    from bean.runtime.native_orchestration import NativeOrchestrator
    root, session, _ = world
    relations = TypedRelations()
    first = relations.observe(subject="sample", predicate="part_of", target="fixture",
                              source_ref="synthetic:first", evidence_refs=["test:first"])
    second = relations.observe(subject="fixture", predicate="part_of", target="assembly",
                               source_ref="synthetic:second", evidence_refs=["test:second"])
    model = Model(json.dumps({"steps": [
        {"tool": "query_world_relations", "args": {"subject": "sample", "predicate": "part_of", "target": "assembly"}},
        {"tool": "infer_relations", "args": {
            "facts": [
                ["sample", "part_of", "fixture", {"$step": 0, "path": ["results", 0, "evidence_claim_ids", 0]}],
                ["fixture", "part_of", "assembly", {"$step": 0, "path": ["results", 0, "evidence_claim_ids", 1]}]],
            "patterns": [["?a", "part_of", "?b"], ["?b", "part_of", "?c"]],
            "conclusion": ["?a", "within", "?c"]}},
        {"tool": "focused_world_memory", "args": {"query": "sample fixture", "limit": 3}}
    ]}))
    cycle = GoalCycle({"run_experiment": lambda goal: {"status": "unknown"}})
    runner = NativeOrchestrator(Core(model), cycle, session_uuid=session)
    plan_id = runner.submit("Compose a synthetic world proof and recover related observations")["plan_id"]
    assert cycle.poll_due()[0]["status"] == "success"
    # Reopen the canonical database and rebuild the real runtime registry.
    get_store().close()
    _local.conn = None
    init_store(str(root / "bean_core.sqlite"))
    resumed_cycle = GoalCycle({"run_experiment": lambda goal: {"status": "unknown"}})
    resumed = NativeOrchestrator(Core(model), resumed_cycle, session_uuid=begin_session())
    assert resumed_cycle.poll_due()[0]["status"] == "success"
    assert resumed_cycle.poll_due()[0]["status"] == "success"
    result = resumed.status(plan_id)
    assert result["status"] == "completed"
    proof = result["steps"][1]["output"]["inferences"][0]
    assert proof["relation"] == ["sample", "within", "assembly"]
    assert proof["evidence_sets"] == [sorted([first["claim_id"], second["claim_id"]])]
    assert first["claim_id"] in {x["claim_id"] for x in result["steps"][2]["output"]["claims"]}
    assert resumed_cycle.poll_due() == []
    assert len(model.calls) == 1


def test_contested_prefix_does_not_propagate_and_unknown_read_can_finish(world):
    from bean.cognition.typed_relations import TypedRelations
    from bean.runtime.native_orchestration import NativeOrchestrator
    _, session, _ = world
    relations = TypedRelations()
    for a, b in (("a", "b"), ("b", "c"), ("c", "d")):
        relations.observe(subject=a, predicate="part_of", target=b,
                          source_ref="synthetic:edge", evidence_refs=["test:edge"])
    relations.observe(subject="a", predicate="part_of", target="c", polarity="refute",
                      source_ref="synthetic:refutation", evidence_refs=["test:refutation"])
    assert relations.query(subject="a", predicate="part_of", target="c")["status"] == "contested"
    assert relations.query(subject="a", predicate="part_of", target="d")["status"] == "unknown"
    model = Model(json.dumps({"steps": [
        {"tool": "query_world_relations", "args": {"subject": "a", "predicate": "part_of", "target": "d"}},
        {"tool": "focused_world_memory", "args": {"query": "nonexistent observation"}}
    ]}))
    cycle = GoalCycle({"run_experiment": lambda goal: {"status": "unknown"}})
    runner = NativeOrchestrator(Core(model), cycle, session_uuid=session)
    plan_id = runner.submit("Check absence of a clean world proof")["plan_id"]
    assert cycle.poll_due()[0]["status"] == "success"
    assert cycle.poll_due()[0]["status"] == "success"
    result = runner.status(plan_id)
    assert result["status"] == "completed"
    assert result["steps"][0]["output"]["status"] == "unknown"
    assert result["steps"][0]["output"]["results"] == []
    assert len(model.calls) == 1


def test_working_memory_reuses_old_execution_in_planner_and_preserves_session_scope(world):
    from bean.runtime.native_orchestration import NativeOrchestrator
    root, session, _ = world
    model = Model(json.dumps({"steps": [{"tool": "numeric_context",
        "args": {"history": [2, 4, 6, 8]}}]}))
    model.adapter_name = "synthetic_fixture"
    cycle = GoalCycle({"run_experiment": lambda goal: {"status": "unknown"}})
    runner = NativeOrchestrator(Core(model), cycle, session_uuid=session)
    old = runner.submit("synthetic orbital velocity context")
    assert cycle.poll_due()[0]["status"] == "success"
    pid = old["steps"][0]["proposal_id"]
    memory = runner.working_memory.search("orbital velocity")
    assert pid in memory["memories"][0]["source_ids"]
    runner.working_memory.focus([pid])
    get_store().close()
    _local.conn = None
    init_store(str(root / "bean_core.sqlite"))
    resumed_cycle = GoalCycle({"run_experiment": lambda goal: {"status": "unknown"}})
    resumed = NativeOrchestrator(Core(model), resumed_cycle, session_uuid=session)
    assert resumed.working_memory.search("unrelated")["memories"][0]["focused"] is True
    resumed.submit("use orbital velocity evidence")
    assert "Relevant prior execution evidence" in model.calls[-1][0]
    assert pid in model.calls[-1][0]
    other = NativeOrchestrator(Core(model), GoalCycle({
        "run_experiment": lambda goal: {"status": "unknown"}}), session_uuid=begin_session())
    assert other.working_memory.search("orbital velocity")["memories"] == []
    with pytest.raises(ValueError):
        other.working_memory.focus([pid])
