from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.action_types import ActionCall, ActionResult
from disciple.assistant_pipeline import resolve_pre_model_turn
from disciple.control import (
    ActionValidationError,
    ControlActionService,
    ControlController,
    ControlError,
    action_tool_definitions,
    validate_action_call,
)
from disciple.db import Database
from disciple.domain_router import route_domain
from disciple.evaluation_cases import build_small_model_evaluation_cases
from disciple.model_profiles import model_capability_profile
from disciple.local_intents import handle_local_intent
from disciple.pending import load_pending
from disciple.prompts import control_system_prompt
from disciple.transcript_eval import (
    ScriptedProvider,
    TranscriptEvaluationHarness,
    WeakModelProvider,
)
from disciple.references import RecentReference
from disciple.workflows import execute_bounded_workflow


NOW = datetime(2026, 7, 24, 12, 0, tzinfo=ZoneInfo("Europe/Vilnius"))


def test_evaluation_catalog_has_120_declared_database_first_cases() -> None:
    cases = build_small_model_evaluation_cases()
    assert len(cases) == 120
    assert len({case.case_id for case in cases}) == 120
    required = {
        "normal_conversation",
        "explicit_memory",
        "proactive_memory",
        "temporary_not_saved",
        "sensitive_not_saved",
        "notes",
        "conversation_summaries",
        "habits",
        "proposed_habits",
        "habit_modifications",
        "projects",
        "project_note_linking",
        "calendar_events",
        "calendar_movement",
        "calendar_batches",
        "today",
        "ambiguity",
        "duplicate_names",
        "short_references",
        "acceptance",
        "rejection_cancellation",
        "undo",
        "destructive_confirmation",
        "provider_failure",
        "malformed_output",
        "false_refusal_success",
        "topic_changes",
    }
    assert required <= {case.category for case in cases}
    for case in cases:
        assert case.transcript
        assert 0 <= case.maximum_provider_requests <= 2
        assert isinstance(case.expected_database_state, dict)


def test_120_case_evaluation_is_database_clean_and_within_request_bounds() -> None:
    report = TranscriptEvaluationHarness(now=NOW).run(
        build_small_model_evaluation_cases()
    )
    assert report.total == 120
    assert report.passed == 120
    assert report.score == 1.0
    assert all(
        outcome.provider_requests
        <= next(
            case.maximum_provider_requests
            for case in build_small_model_evaluation_cases()
            if case.case_id == outcome.case_id
        )
        for outcome in report.outcomes
    )


@pytest.mark.parametrize(
    "personality", WeakModelProvider.PERSONALITIES
)
def test_weak_model_personalities_never_write_or_fabricate_success(
    personality: str,
) -> None:
    database = Database(":memory:")
    provider = WeakModelProvider(personality)
    if personality == "duplicate_tool_call":
        result = ControlController(database, provider).run(
            "Create a project called NEO.",
            now=NOW,
            require_action=True,
            allowed_tools=("create_project", "request_clarification"),
        )
        assert result.changed
        assert [item.name for item in database.list_projects()] == ["NEO"]
        assert provider.request_count == 1
        database.close()
        return
    with pytest.raises((ControlError, ActionValidationError, KeyError)):
        ControlController(database, provider).run(
            "Create a project called NEO.",
            now=NOW,
            require_action=True,
            allowed_tools=("create_project", "request_clarification"),
        )
    assert database.list_projects() == []
    assert database.list_notes() == []
    assert database.list_habits() == []
    assert database.list_events() == []
    assert provider.request_count <= 2
    database.close()


def test_provider_paths_share_one_canonical_action_call() -> None:
    call = validate_action_call(
        ActionCall(
            "create_project",
            {"name": "NEO"},
            source="model_json",
            confidence=0.8,
            originating_message_id=4,
        )
    )
    assert call.validated
    assert call.action_name == "create_project"
    assert call.source == "model_json"
    database = Database(":memory:")
    result = ControlActionService(database).execute(call, now=NOW)
    assert isinstance(result, ActionResult)
    assert result.committed
    assert database.get_project(result.affected_record_ids[0]).name == "NEO"
    assert result.visible_message == "Created project “NEO”."
    database.close()


def test_executor_rejects_unvalidated_canonical_calls() -> None:
    database = Database(":memory:")
    with pytest.raises(ActionValidationError):
        ControlActionService(database).execute(
            ActionCall("create_project", {"name": "NEO"}), now=NOW
        )
    assert database.list_projects() == []
    database.close()


@pytest.mark.parametrize(
    ("message", "domain", "actions", "needs_model"),
    (
        ("I prefer short plans.", "memory", (), False),
        (
            "Move my dentist appointment to 4.",
            "calendar",
            ("update_event", "request_clarification"),
            True,
        ),
        (
            "Save this conversation as Weekly Focus.",
            "notes",
            ("create_conversation_note", "request_clarification"),
            True,
        ),
        (
            "I need to exercise every weekday.",
            "habits",
            ("create_habit", "request_clarification"),
            True,
        ),
        ("Can Disciple create projects?", "conversation", (), True),
        ("I prefer tea today.", "conversation", (), True),
    ),
)
def test_domain_router_is_bounded_and_statement_aware(
    message: str,
    domain: str,
    actions: tuple[str, ...],
    needs_model: bool,
) -> None:
    routed = route_domain(message)
    assert routed.selected_domain == domain
    assert routed.candidate_actions == actions
    assert routed.model_request_necessary is needs_model
    assert len(routed.candidate_actions) <= 4


def test_routed_tool_retrieval_does_not_expose_unrelated_domains() -> None:
    route = route_domain("Move my dentist appointment to 4 PM.")
    exposed = {
        item["function"]["name"]
        for item in action_tool_definitions(route.candidate_actions)
    }
    assert exposed <= {
        "update_event",
        "request_clarification",
        "no_action",
    }
    assert not exposed & {
        "create_note",
        "create_habit",
        "create_project",
        "save_context_note",
    }


def test_pipeline_resolves_pending_before_normal_routing_with_zero_requests() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    first = resolve_pre_model_turn(
        database,
        session_id,
        "Schedule 40 hours for NEO next week.",
        now=NOW,
    )
    # No matching project yet: this is a local clarification, not a provider
    # turn, and its pending record owns the continuation.
    assert first.local_result is not None
    assert not first.provider_request_necessary
    assert load_pending(database, session_id, now=NOW) is not None
    database.close()


def test_model_profiles_use_metadata_and_conservative_defaults() -> None:
    unknown = model_capability_profile("custom/local-9b")
    assert not unknown.native_tool_calling
    assert unknown.maximum_recommended_tools == 4
    discovered = model_capability_profile(
        "custom/local-9b",
        {
            "supported_parameters": ["tools", "response_format"],
            "capabilities": {
                "native_tool_calling": True,
                "strict_json_schema": True,
                "maximum_recommended_tools": 2,
            },
        },
    )
    assert discovered.native_tool_calling
    assert discovered.strict_json_schema
    assert discovered.maximum_recommended_tools == 2
    assert discovered.preferred_control_mode == "native_tools"


def test_action_prompt_and_schema_retrieval_have_hard_small_model_bounds() -> None:
    assert len(control_system_prompt()) < 500
    tools = action_tool_definitions(
        ("update_event", "request_clarification")
    )
    assert len(tools) <= 4
    assert sum(len(str(tool)) for tool in tools) < 5_000


def test_private_safe_metrics_split_payload_costs_and_repairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = []
    monkeypatch.setattr(
        "disciple.control.record_behavior_metric", captured.append
    )
    database = Database(":memory:")
    provider = ScriptedProvider(
        (
            '{"tool":"create_project","arguments":',
            '{"tool":"create_project","arguments":{"name":"NEO"}}',
        )
    )
    result = ControlController(database, provider).run(
        "Create a project called NEO.",
        now=NOW,
        require_action=True,
        allowed_tools=("create_project", "request_clarification"),
    )
    assert result.changed
    assert provider.request_count == 2
    metric = captured[-1]
    assert metric.provider_request_count == 2
    assert metric.repair_attempt_count == 1
    assert metric.tools_exposed <= 4
    assert metric.system_prompt_character_count > 0
    assert metric.schema_character_count > 0
    assert metric.context_character_count >= 0
    assert metric.conversation_history_character_count == 0
    assert not hasattr(metric, "prompt")
    database.close()


def test_recent_event_move_executes_locally_and_undo_restores_prior_state() -> None:
    database = Database(":memory:")
    created = ControlActionService(database).execute(
        validate_action_call(
            ActionCall(
                "create_event",
                {
                    "title": "Dentist",
                    "when": "next Tuesday at 3 PM",
                    "duration_minutes": 60,
                },
            )
        ),
        now=NOW,
    )
    event_id = created.affected_record_ids[0]
    original = database.get_event(event_id)
    moved = execute_bounded_workflow(
        database,
        "Move it to 4.",
        (RecentReference("event", event_id, "Dentist"),),
        now=NOW,
        execute_direct_modifications=True,
    )
    assert moved is not None and moved.changed and moved.rounds == 0
    assert database.get_event(event_id).start_datetime.hour == 16
    assert moved.action_result is not None
    assert moved.action_result.previous_state == original
    assert moved.undo is not None
    moved.undo.apply(database)
    assert database.get_event(event_id) == original
    database.close()


def test_batch_followup_after_weekdays_is_a_zero_request_verified_noop() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    project = database.create_project("NEO")
    question = handle_local_intent(
        database,
        session_id,
        "Schedule 40 hours for NEO next week.",
        now=NOW,
    )
    assert question is not None and not question.changed
    scheduled = handle_local_intent(
        database, session_id, "Use weekdays.", now=NOW
    )
    assert scheduled is not None and scheduled.changed
    references = scheduled.references
    verified = handle_local_intent(
        database,
        session_id,
        "Do it.",
        now=NOW,
        references=references,
    )
    assert verified is not None and verified.rounds == 0
    assert "already" in verified.reply
    assert len(database.list_events()) == 5
    assert all(event.project_id == project.id for event in database.list_events())
    database.close()
