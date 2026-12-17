#!/usr/bin/env python3
"""
bean_run.py

Start BEAN. This is the entry point for the Jetson.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from bean.runtime.bootstrap import start_bean, shutdown_bean
from bean.body.config_loader import load_registry
from bean.body.state import BodyState
from bean.motion.safety import MotionSafety
from bean.motion.simulator import MotionSimulator
from bean.motion.skills import SkillLibrary, seed_initial_skills
from bean.motion.teaching import TeachingLayer
from bean.world.model_store import ModelStore
from bean.world.self_model import SelfModel
from bean.world.world_model import WorldModel
from bean.world.updater import ModelUpdater
from bean.cognition.significance import SignificanceScorer
from bean.cognition.significance_weights import SignificanceWeightManager
from bean.cognition.surprise import SurpriseDetector
from bean.cognition.preference import PreferenceEngine
from bean.cognition.drive import DriveEvaluator
from bean.cognition.goal_state import GoalStateEngine
from bean.cognition.consolidation import ConsolidationEngine
from bean.cognition.state_collapse import StateCollapseManager
from bean.cognition.coherence import CoherenceEngine
from bean.cognition.entropy import EntropySource
from bean.runtime.monitor import SystemMonitor
from bean.runtime.watcher import BeanWatcher, DirectoryReportReader, load_watch_specs
from bean.memory.store import get_store
import json
from bean.runtime.inbox import CommandInbox
from bean.runtime.inbox_handlers import register_all
from bean.runtime.tick_handlers import build_default_handlers
from bean.runtime.loop import BeanLoop
from bean.memory.event_logger import log_event, EventType, Source, Severity


def initialize_optional_brain_layers(session_uuid: str):
    """Initialize schema-backed brain layers without enabling physical motion."""
    results = {}
    try:
        from bean.memory.origin import ensure_origin_records
        results["origin_covenant"] = ensure_origin_records(session_uuid)
    except Exception as exc:
        results["origin_covenant"] = str(exc)
    try:
        from bean.relationship.relationship_store import RelationshipStore
        RelationshipStore()
        results["relationship"] = True
    except Exception as exc:
        results["relationship"] = str(exc)
    try:
        from bean.wisdom.schema import init_wisdom_schema
        init_wisdom_schema()
        results["wisdom"] = True
    except Exception as exc:
        results["wisdom"] = str(exc)
    try:
        from bean.reasoning.schema import init_reasoning_schema
        init_reasoning_schema()
        results["reasoning"] = True
    except Exception as exc:
        results["reasoning"] = str(exc)
    try:
        from bean.speculation.hypothesis_store import init_speculation_schema
        init_speculation_schema()
        results["speculation"] = True
    except Exception as exc:
        results["speculation"] = str(exc)
    severity = Severity.INFO if all(value is True or isinstance(value, dict) for value in results.values()) else Severity.WARN
    log_event(
        session_uuid,
        EventType.CONFIG_CHANGE,
        "Optional brain layer initialization complete.",
        Source.SYSTEM,
        subtype="optional_brain_layers_initialized",
        severity=severity,
        data=results,
    )
    return results


def main():
    parser = argparse.ArgumentParser(description="Start BEAN runtime loop.")
    parser.add_argument("--ticks", type=int, default=None, help="Stop after N ticks")
    parser.add_argument("--hz", type=float, default=1.0, help="Tick rate in Hz")
    parser.add_argument("--db", type=str, default=None, help="Path to SQLite memory DB")
    parser.add_argument("--no-seed", action="store_true", help="Skip seeding initial skills")
    args = parser.parse_args()

    tick_rate = float(os.environ.get("BEAN_TICK_HZ", args.hz))
    db_path = os.environ.get("BEAN_DB_PATH", args.db)
    inbox_dir = os.environ.get("BEAN_INBOX_DIR", None)

    ctx = start_bean(db_path=db_path)
    session_uuid = ctx["session_uuid"]

    learning_service = None
    neural_service = None
    native_reasoning_service = None
    try:
        initialize_optional_brain_layers(session_uuid)

        registry = load_registry()
        body_state = BodyState(registry=registry)
        safety = MotionSafety(registry=registry)
        simulator = MotionSimulator(body_state=body_state)
        library = SkillLibrary()
        teaching = TeachingLayer(safety, simulator, library, body_state)

        if not args.no_seed:
            result = seed_initial_skills(library)
            if result.get("seeded"):
                log_event(session_uuid, EventType.CAPABILITY_CHANGE, f"Seeded initial skills: {result['seeded']}", Source.SYSTEM, data=result)

        body_state.write_to_memory(session_uuid)

        model_store = ModelStore()
        self_model = SelfModel(store=model_store)
        world_model = WorldModel(store=model_store)
        model_updater = ModelUpdater(self_model, world_model, model_store)
        model_updater.run(session_uuid, trigger="session_start")

        weight_mgr = SignificanceWeightManager()
        weights = weight_mgr.load_or_create()
        scorer = SignificanceScorer(
            type_scores=weights.event_type_weights,
            severity_modifiers=weights.severity_modifiers,
            subtype_modifiers=weights.subtype_modifiers,
        )
        state_mgr = StateCollapseManager()
        state_mgr.seed_initial_states()
        entropy = EntropySource()
        entropy.seed_from_event_log(session_uuid)
        consolidation = ConsolidationEngine(
            scorer=scorer,
            surprise_detector=SurpriseDetector(model_store=model_store),
            preference_engine=PreferenceEngine(),
            drive_evaluator=DriveEvaluator(),
            goal_engine=GoalStateEngine(),
            model_updater=model_updater,
        )
        coherence = CoherenceEngine(state_manager=state_mgr, entropy=entropy)

        monitor = SystemMonitor()
        inbox = CommandInbox(inbox_dir=inbox_dir) if inbox_dir else CommandInbox()
        watcher = None
        watch_config = os.environ.get("BEAN_WATCH_CONFIG")
        if watch_config:
            watch_report_dir = os.environ.get("BEAN_WATCH_REPORT_DIR")
            if not watch_report_dir:
                raise ValueError("BEAN_WATCH_REPORT_DIR is required with BEAN_WATCH_CONFIG")
            def log_watcher_event(event):
                log_event(
                    session_uuid, EventType.OBSERVATION,
                    "Watcher report transition: " + event["key"],
                    Source.SYSTEM, subtype="watcher_transition", data=event,
                )
            watcher = BeanWatcher(
                load_watch_specs(watch_config),
                DirectoryReportReader(watch_report_dir),
                event_sink=log_watcher_event,
            )
            rows = get_store().fetchall(
                "SELECT data FROM events WHERE subtype=? ORDER BY id DESC LIMIT 5000",
                ("watcher_transition",),
            )
            recovered = []
            corrupt_count = 0
            for row in reversed(rows):
                if not row["data"]:
                    continue
                try:
                    recovered.append(json.loads(row["data"]))
                except (TypeError, json.JSONDecodeError):
                    corrupt_count += 1
            watcher.restore_events(recovered)
            if corrupt_count:
                log_event(
                    session_uuid, EventType.ERROR,
                    "Watcher restore skipped malformed historical JSON.",
                    Source.SYSTEM, subtype="watcher_restore_invalid_json",
                    severity=Severity.WARN, data={"skipped_events": corrupt_count},
                )
            ctx["watcher"] = watcher
        # Lab 011 is opt-in. The trusted local config may select only the
        # explicitly registered safe actions below; arbitrary commands are
        # never deserialized into Python callables, shell or network effects.
        task_engine = None
        task_config = os.environ.get("BEAN_TASK_CONFIG")
        if task_config:
            from bean.runtime.task_engine import TaskEngine, load_task_specs
            from bean.relationship.maintenance import RelationshipMaintenanceEngine
            from bean.cognition.inner_weather import InnerWeatherEngine

            def task_integrity_check():
                result = get_store().fetchone("PRAGMA quick_check")
                checked = result[0] if result else None
                if checked is None:
                    return {"status": "n/a", "reason": "database_unavailable"}
                if checked != "ok":
                    raise RuntimeError("SQLite quick_check failed")
                return {"status": "verified", "database": "ok"}

            def task_watch_reports():
                if watcher is None:
                    return {"status": "n/a", "reason": "watcher_not_configured"}
                reports = watcher.poll_due(force=True)
                if not reports:
                    return {"status": "n/a", "reason": "no_report_snapshots"}
                statuses = [entry.get("status") for entry in reports.values()]
                aggregate = ("verified" if all(s == "verified" for s in statuses)
                             else "n/a" if all(s in ("n/a", "stale") for s in statuses)
                             else "partial")
                return {"status": aggregate, "reports": reports}

            safe_actions = {
                "integrity_check": task_integrity_check,
                "watch_reports": task_watch_reports,
                "inner_weather": lambda: InnerWeatherEngine().generate(session_uuid).to_dict(),
                "relationship_review": lambda: RelationshipMaintenanceEngine().run(
                    session_uuid=session_uuid, event_limit=50),
            }
            def log_task_result(event):
                log_event(session_uuid, EventType.OBSERVATION,
                          "Task transition: " + event["task_id"],
                          Source.SYSTEM, subtype="durable_task_transition", data=event)
            task_engine = TaskEngine(safe_actions, event_sink=log_task_result)
            task_engine.recover_interrupted()
            task_engine.configure(load_task_specs(task_config))
            ctx["task_engine"] = task_engine

        # BEAN's own persisted cognition goals become executable internal
        # experiences. This invokes real registered Core operations, never
        # arbitrary commands proposed by a model. Disable with 0/off/false.
        goal_cycle = None
        if os.environ.get("BEAN_GOAL_CYCLE", "1").strip().lower() not in (
                "0", "off", "false", "no"):
            from bean.runtime.goal_cycle import GoalCycle
            from bean.reflection.reflect import run_reflection

            def goal_event(receipt):
                log_event(
                    session_uuid, EventType.OBSERVATION,
                    "Autonomous internal goal outcome: " + receipt["action_type"],
                    Source.SYSTEM, subtype="autonomous_goal_cycle",
                    data=receipt,
                )

            goal_cycle = GoalCycle({
                "update_models": lambda goal: model_updater.run(
                    session_uuid, trigger="autonomous_goal"),
                "run_reflection": lambda goal: run_reflection(
                    session_uuid, trigger_type="autonomous_goal"),
            }, event_sink=goal_event)
            goal_cycle.recover_interrupted()
            ctx["goal_cycle"] = goal_cycle

        handlers = build_default_handlers(
            monitor,
            inbox,
            teaching,
            model_updater=model_updater,
            consolidation_engine=consolidation,
            coherence_engine=coherence,
            watcher=watcher,
            task_engine=task_engine,
            goal_cycle=goal_cycle,
        )
        loop = BeanLoop(ctx, handlers, tick_rate_hz=tick_rate, max_ticks=args.ticks)
        register_all(
            inbox,
            loop,
            teaching,
            monitor,
            ctx,
            model_updater=model_updater,
            consolidation_engine=consolidation,
            coherence_engine=coherence,
            state_manager=state_mgr,
        )
        # Connect real local Q-learning when a durable learning DB is configured.
        # External applications must supply actual observations and rewards.
        learning_db = os.environ.get("BEAN_LEARNING_DB")
        if learning_db:
            from bean.learning.runtime import LearningRuntime, register_learning_handlers
            learning_actions = json.loads(os.environ.get(
                "BEAN_LEARNING_ACTIONS", '["up","right","down","left"]'))
            learning_service = LearningRuntime(
                learning_db, actions=learning_actions)
            register_learning_handlers(inbox, learning_service)
            ctx["learning_service"] = learning_service

        # Stdlib neural learning (Lab030/031): generalizing Q-learner, learned
        # recall from usefulness feedback, sleep consolidation with holdout-
        # gated promotion. Separate SQLite; no PyTorch required.
        neural_db = os.environ.get("BEAN_NEURAL_DB")
        if neural_db:
            from bean.neural.service import NeuralLearningService, register_neural_handlers
            neural_service = NeuralLearningService(neural_db)
            register_neural_handlers(inbox, neural_service,
                                     claims_conn=lambda: get_store()._conn())
            ctx["neural_service"] = neural_service

        # Self-knowledge: fold every configured learning journal back into
        # BEAN's self-model, Brain 0.13 hypotheses and the canonical event
        # spine (read-only, chain-verified, logged only on change).
        from bean.cognition.self_knowledge import SelfKnowledge, register_self_knowledge_handlers
        default_ledger = Path(__file__).resolve().parent / "research" / "learning_ledger.jsonl"
        sk_sources = {
            "selector": os.environ.get("BEAN_SELECTOR_DB"),
            "experience": os.environ.get("BEAN_EXPERIENCE_DB"),
            "neural": neural_db,
            "policy": learning_db,
            "reasoning": os.environ.get("BEAN_REASONING_LESSONS_DB") or str(
                Path(ctx["db_path"]).with_name("bean_reasoning_lessons.sqlite3")),
            "ledger": os.environ.get("BEAN_RESEARCH_LEDGER") or (str(default_ledger) if default_ledger.exists() else None),
        }
        # Opt-in self-correction: conclusions of BEAN's own investigations may set aside stale or
        # untrusted evidence in the method selector and lower trust in a feedback source shown wrong.
        sk_selector, sk_trust = None, None
        if os.environ.get("BEAN_SELF_CORRECTION") == "1" and sk_sources["selector"]:
            from bean.learning.method_selection import MethodSelector
            from bean.relationship.trust_model import TrustModel
            # BEAN_ANALOGY=1: borrow experience from the known task family new ones behave like
            # (outcome analogy, and description analogy weighted by which features have proven to matter).
            analogy = os.environ.get("BEAN_ANALOGY") == "1"
            sk_selector, sk_trust = MethodSelector(sk_sources["selector"], analogy=analogy,
                                                   analogy_relevance=analogy), TrustModel()
            ctx["method_selector"] = sk_selector
        self_knowledge = SelfKnowledge({k: v for k, v in sk_sources.items() if v}, selector=sk_selector,
                                       trust_model=sk_trust, self_correct=sk_selector is not None,
                                       generalize=sk_selector is not None, use_patterns=sk_selector is not None)
        # The universal interface (ASK / TELL / KNOW) over THIS running Core: same store, same selector, same
        # self-knowledge. Reachable through the CommandInbox (core_ask / core_tell / core_know, the transport
        # the Bridge and EZ-FEA already use). For HTTP/MCP run `python -m bean.interface serve` on the same
        # BEAN_CORE_HOME instead of a second live host.
        if sk_selector is not None and os.environ.get("BEAN_CORE_INTERFACE") == "1":
            from bean.interface import BeanCore
            core_interface = BeanCore(home=Path(ctx["db_path"]).parent, core_db=ctx["db_path"],
                                      selector_db=sk_sources["selector"],
                                      attach_store=True, selector=sk_selector, self_knowledge=self_knowledge,
                                      session_uuid=session_uuid)
            inbox.register("core_ask", lambda msg, _: core_interface.ask(msg.sender, **msg.args))
            inbox.register("core_tell", lambda msg, _: core_interface.tell(msg.sender, **msg.args))
            inbox.register("core_know", lambda msg, _: core_interface.know(msg.sender, **msg.args))
        register_self_knowledge_handlers(inbox, self_knowledge, lambda: session_uuid)
        ctx["self_knowledge"] = self_knowledge
        try:
            self_knowledge.sync(session_uuid)
        except Exception as exc:  # never block boot on self-knowledge
            log_event(session_uuid, EventType.WARNING, f"self-knowledge sync failed at boot: {exc}", Source.SYSTEM)
        handlers.register(
            "self_knowledge",
            lambda tick, sid, c: self_knowledge.sync(sid),
            interval=int(os.environ.get("BEAN_SELF_KNOWLEDGE_TICKS", "300")))

        # BEAN Core's owned reasoning path: generation, reflection, source-
        # linked memory, measured comparison and selected future decisions.
        # Separate SQLite from the Q learner; no automatic mock inference.
        reasoning_enabled = os.environ.get(
            "BEAN_REASONING_ENABLED", "1").strip().lower() not in (
                "0", "false", "off", "no")
        if reasoning_enabled:
            # Default-on native cognition. Its journal is distinct from the
            # canonical event database and next to it for portable backups.
            reasoning_db = os.environ.get("BEAN_REASONING_LESSONS_DB") or str(
                Path(ctx["db_path"]).with_name("bean_reasoning_lessons.sqlite3"))
            from bean.learning.reasoning_service import (
                NativeReasoningService, register_native_reasoning_handlers)
            provider = os.environ.get("BEAN_REASONING_PROVIDER", "local_llamacpp").strip().lower()
            model = None
            if provider == "openrouter":
                from bean.reasoning.openrouter_provider import OpenRouterProvider
                model = OpenRouterProvider()
            elif provider == "openai":
                from bean.reasoning.openai_provider import OpenAIProvider
                model = OpenAIProvider()
            elif provider in ("local_llamacpp", "llamacpp"):
                from bean.reasoning.local_llamacpp_provider import LocalLlamaCppProvider
                model = LocalLlamaCppProvider()
            elif provider == "ollama":
                from bean.reasoning.ollama_provider import OllamaProvider
                model = OllamaProvider()
            elif provider:
                raise ValueError("Unknown BEAN reasoning provider: " + provider)
            native_reasoning_service = NativeReasoningService(
                reasoning_db, model=model)
            register_native_reasoning_handlers(inbox, native_reasoning_service)
            ctx["native_reasoning_service"] = native_reasoning_service
            # Register the bounded, provider-free native experiment only after
            # the actual reasoning service exists. GoalCycle retains its
            # original SQLite claim/outcome/restart semantics.
            if goal_cycle is not None:
                from bean.runtime.digital_experiment import make_local_reasoning_experiment
                experiment_action = make_local_reasoning_experiment(
                    native_reasoning_service)
                # A trusted local curriculum enables genuine Core-model code
                # writing and independent frozen-test feedback. The native
                # curiosity/GoalCycle path continues to own goal selection,
                # execution receipts and non-replay after restart.
                skill_catalog_path = os.environ.get("BEAN_SKILL_CATALOG")
                skill_catalog = None
                skill_db = None
                transfer_projects = None
                if skill_catalog_path:
                    from bean.runtime.native_skill_experiment import (
                        load_skill_catalog, make_native_skill_experiment,
                        propose_skill_from_curiosity, advance_skill_curriculum)
                    skill_catalog = load_skill_catalog(skill_catalog_path)
                    base = Path(ctx["db_path"]).parent
                    skill_journal = os.environ.get(
                        "BEAN_SKILL_JOURNAL", str(base / "bean_skill_trials.sqlite"))
                    skill_db = Path(skill_journal).with_name("verified_skills.sqlite")
                    transfer_projects = json.loads(os.environ.get(
                        "BEAN_SKILL_TRANSFER_PROJECTS", "{}"))
                    experiment_action = make_native_skill_experiment(
                        native_reasoning_service,
                        catalog=skill_catalog,
                        journal_path=skill_journal,
                        skill_db=skill_db,
                        output=os.environ.get(
                            "BEAN_SKILL_OUTPUT", str(base / "bean_skill_artifacts")),
                        fallback=experiment_action)
                goal_cycle.actions["run_experiment"] = experiment_action
                # 2026-11-23: wire the existing Core model and capability
                # handlers into durable multi-step execution, not a second agent.
                from bean.runtime.native_orchestration import (
                    NativeOrchestrator, register_orchestration_handlers)
                orchestrator = NativeOrchestrator(
                    native_reasoning_service, goal_cycle, session_uuid=session_uuid,
                    skill_catalog=skill_catalog, skill_action=experiment_action,
                    skill_db=skill_db, transfer_projects=transfer_projects)
                # Bind existing domain services to the same model and GoalCycle.
                from bean.runtime.orchestration_domains import register_domain_tools
                register_domain_tools(
                    orchestrator, body_state=body_state, motion_safety=safety,
                    simulator=simulator, model_store=model_store,
                    artifact_root=os.environ.get(
                        "BEAN_ORCHESTRATION_ARTIFACTS",
                        str(Path(ctx["db_path"]).parent / "bean_artifacts")))
                # 2026-11-24: historical evidence remains in the original
                # archive, accessible as source material to native plans.
                from bean.runtime.research_archive import ResearchArchive, register_archive
                archive = ResearchArchive(os.environ.get(
                    "BEAN_RESEARCH_ARCHIVE",
                    str(Path(ctx["db_path"]).parent / "research-archive")))
                register_archive(orchestrator, inbox, archive)
                ctx["research_archive"] = archive
                # Acquired code stays in a host-isolated worker, not Core.
                retained_socket = os.environ.get("BEAN_RETAINED_SKILL_SOCKET")
                if retained_socket:
                    from bean.runtime.retained_lab import register_retained_lab
                    register_retained_lab(orchestrator, inbox, retained_socket)
                catalog_socket = os.environ.get("BEAN_RETAINED_CATALOG_SOCKET")
                if catalog_socket:
                    from bean.runtime.retained_catalog_client import register_skill_catalog
                    register_skill_catalog(orchestrator, inbox, catalog_socket)
                register_orchestration_handlers(inbox, orchestrator)
                ctx["native_orchestrator"] = orchestrator
                if skill_catalog_path:
                    # A configured host curriculum is drained by the existing
                    # GoalCycle, without waiting for hourly external automation.
                    # Keep curiosity-only selection available as an explicit mode.
                    if os.environ.get("BEAN_SKILL_CURRICULUM_MODE", "continuous") == "continuous":
                        handlers.register(
                            "bean_skill_curriculum",
                            lambda tick, session_uuid, ctx: advance_skill_curriculum(
                                native_reasoning_service, catalog=skill_catalog,
                                session_uuid=session_uuid),
                            interval=1)
                    else:
                        discovery_ticks = int(os.environ.get(
                            "BEAN_SKILL_CURIOSITY_TICKS", "300"))
                        handlers.register(
                            "bean_skill_curiosity",
                            lambda tick, session_uuid, ctx: propose_skill_from_curiosity(
                                native_reasoning_service, catalog=skill_catalog,
                                session_uuid=session_uuid),
                            interval=discovery_ticks)
            # Native read-only web research; it makes no network request at
            # startup and uses Core's existing wisdom/reasoning memory owner.
            from bean.research.research_service import (
                WebResearchService, register_web_research_handlers)
            web_research_service = WebResearchService(native_reasoning_service)
            register_web_research_handlers(inbox, web_research_service)
            ctx["web_research_service"] = web_research_service
        # Recover the original Bridge thinking blocks as native Core commands.
        # cognition_reason delegates to the ONE selected Core reasoning service.
        from bean.modules.builtin import register_core_cognition_handlers
        register_core_cognition_handlers(inbox, ctx)
        loop.run()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import traceback
        log_event(session_uuid, EventType.ERROR, f"Unhandled exception in bean_run.py: {e}", Source.SYSTEM, data={"traceback": traceback.format_exc()})
        raise
    finally:
        if learning_service is not None:
            learning_service.close()
        if neural_service is not None:
            neural_service.close()
        if native_reasoning_service is not None:
            native_reasoning_service.close()
        shutdown_bean(ctx, reason="clean")


if __name__ == "__main__":
    main()
