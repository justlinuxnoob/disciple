"""Disciple-specific, database-first transcript reliability evaluation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from disciple.assistant_pipeline import resolve_pre_model_turn
from disciple.control import (
    ControlController,
    ControlError,
    ControlResult,
    execute_direct_read,
)
from disciple.db import Database
from disciple.local_intents import (
    RetryAction,
    project_candidate_from_chat,
    proposal_candidate_from_chat,
    remember_candidate_from_chat,
    save_action_confirmation,
)
from disciple.pending import load_pending
from disciple.prompts import safe_chat_output
from disciple.provider import ProviderError
from disciple.references import load_references, save_references
from disciple.undo import UndoManager, UndoUnavailable
from disciple.workflows import FollowUp, execute_bounded_workflow


@dataclass(frozen=True, slots=True)
class TranscriptTurn:
    role: str
    text: str


@dataclass(frozen=True, slots=True)
class TranscriptCase:
    case_id: str
    category: str
    transcript: tuple[TranscriptTurn, ...]
    expected_route: str
    expected_actions_exposed: tuple[str, ...]
    maximum_provider_requests: int
    expected_clarification: str = ""
    expected_database_state: dict[str, Any] = field(default_factory=dict)
    expected_visible_result: str = ""
    expected_pending_state: str = ""
    expected_undo_state: bool = False
    provider_responses: tuple[str, ...] = ()
    setup: dict[str, tuple[dict[str, Any], ...]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TranscriptOutcome:
    case_id: str
    passed: bool
    checks_passed: int
    checks_total: int
    provider_requests: int
    route: str
    actions_exposed: tuple[str, ...]
    visible_result: str
    database_state: dict[str, Any]
    pending_state: str
    undo_available: bool
    failures: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    outcomes: tuple[TranscriptOutcome, ...]

    @property
    def passed(self) -> int:
        return sum(item.passed for item in self.outcomes)

    @property
    def total(self) -> int:
        return len(self.outcomes)

    @property
    def score(self) -> float:
        checks = sum(item.checks_total for item in self.outcomes)
        return (
            sum(item.checks_passed for item in self.outcomes) / checks
            if checks
            else 0.0
        )

    @property
    def total_provider_requests(self) -> int:
        return sum(item.provider_requests for item in self.outcomes)


class ScriptedProvider:
    """A private fake provider with an exact, inspectable request count."""

    configured = True
    supports_native_tools = False

    def __init__(self, responses: tuple[str, ...]) -> None:
        self.responses = iter(responses)
        self.request_count = 0

    def control(self, _messages: list[dict[str, str]]) -> str:
        self.request_count += 1
        try:
            return next(self.responses)
        except StopIteration as exc:
            raise ProviderError(
                "The fake provider has no scripted response.", kind="response"
            ) from exc

    def chat(self, _messages: list[dict[str, str]]) -> str:
        return self.control(_messages)


class WeakModelProvider(ScriptedProvider):
    """Named small-model failure personalities used by regression tests."""

    PERSONALITIES = (
        "always_prose",
        "malformed_json",
        "wrong_action",
        "wrong_domain",
        "missing_required_argument",
        "duplicate_tool_call",
        "two_unrelated_actions",
        "false_success",
        "false_refusal",
        "ignores_previous_turn",
        "repeats_clarification",
        "note_for_calendar",
        "invented_record_id",
        "unsupported_tool_syntax",
        "partial_batch_events",
    )

    def __init__(self, personality: str) -> None:
        if personality not in self.PERSONALITIES:
            raise ValueError(f"Unknown weak-model personality: {personality}")
        super().__init__((self._response(personality),) * 2)
        self.personality = personality

    @staticmethod
    def _response(personality: str) -> str:
        outputs = {
            "always_prose": "I can take care of that for you.",
            "malformed_json": '{"tool":"create_project","arguments":',
            "wrong_action": _call("create_habit", name="NEO", schedule="daily"),
            "wrong_domain": _call("create_note", title="NEO", body=""),
            "missing_required_argument": _call("create_project"),
            "duplicate_tool_call": (
                _call("create_project", name="NEO")
                + _call("create_project", name="NEO")
            ),
            "two_unrelated_actions": json.dumps(
                [
                    {"tool": "create_project", "arguments": {"name": "NEO"}},
                    {
                        "tool": "create_habit",
                        "arguments": {"name": "Walk", "schedule": "daily"},
                    },
                ]
            ),
            "false_success": "Created project NEO successfully.",
            "false_refusal": "I do not have permission to create projects.",
            "ignores_previous_turn": _call("no_action"),
            "repeats_clarification": _call(
                "request_clarification", question="What do you mean?"
            ),
            "note_for_calendar": _call(
                "create_note", title="Dentist", body="Tuesday at 3"
            ),
            "invented_record_id": _call(
                "update_event", event_id=999999, when="tomorrow at 4 PM"
            ),
            "unsupported_tool_syntax": "<tool>create_project(NEO)</tool>",
            "partial_batch_events": _call(
                "create_event",
                title="NEO work",
                when="next Monday at 9 AM",
                duration_minutes=480,
            ),
        }
        return outputs[personality]


class TranscriptEvaluationHarness:
    """Run transcript cases against isolated in-memory SQLite databases."""

    def __init__(self, *, now: datetime) -> None:
        self.now = now

    def run(self, cases: tuple[TranscriptCase, ...]) -> EvaluationReport:
        return EvaluationReport(tuple(self.run_case(case) for case in cases))

    def run_case(self, case: TranscriptCase) -> TranscriptOutcome:
        database = Database(":memory:")
        session_id = database.default_chat_session()
        self._seed(database, case.setup)
        provider = ScriptedProvider(case.provider_responses)
        undo = UndoManager(database)
        last_user = ""
        visible = ""
        route_name = ""
        exposed: tuple[str, ...] = ()
        try:
            for turn in case.transcript:
                if turn.role == "assistant":
                    message = database.add_chat_message(
                        session_id, "assistant", turn.text
                    )
                    remember_candidate_from_chat(
                        database,
                        session_id,
                        last_user,
                        turn.text,
                        now=self.now,
                        originating_assistant_message_id=message.id,
                    )
                    project_candidate_from_chat(
                        database,
                        session_id,
                        last_user,
                        turn.text,
                        now=self.now,
                        originating_assistant_message_id=message.id,
                    )
                    proposal_candidate_from_chat(
                        database,
                        session_id,
                        turn.text,
                        now=self.now,
                        originating_assistant_message_id=message.id,
                    )
                    visible = turn.text
                    continue
                if turn.role != "user":
                    continue
                last_user = turn.text
                decision = resolve_pre_model_turn(
                    database,
                    session_id,
                    turn.text,
                    now=self.now,
                    references=load_references(database, session_id),
                )
                database.add_chat_message(session_id, "user", decision.message)
                route_name = decision.route.selected_domain
                exposed = decision.route.candidate_actions
                result = decision.local_result
                if isinstance(result, RetryAction):
                    result = ControlController(database, provider).run(
                        result.message,
                        now=self.now,
                        require_action=True,
                        allowed_tools=result.allowed_tools,
                    )
                elif result is None and route_name == "undo":
                    try:
                        visible = undo.undo_latest()
                    except UndoUnavailable as exc:
                        visible = str(exc)
                    continue
                elif (
                    result is None
                    and not decision.provider_request_necessary
                    and exposed
                    and exposed[0] in {
                        "get_today",
                        "list_habits",
                        "list_projects",
                        "list_events",
                    }
                ):
                    result = execute_direct_read(
                        database, exposed[0], now=self.now
                    )
                elif result is None and exposed:
                    workflow = execute_bounded_workflow(
                        database,
                        decision.message,
                        load_references(database, session_id),
                        now=self.now,
                        execute_direct_modifications=True,
                    )
                    action_message = decision.message
                    action_tools = exposed
                    if isinstance(workflow, ControlResult):
                        result = workflow
                    else:
                        if isinstance(workflow, FollowUp):
                            action_message = workflow.message
                            action_tools = workflow.allowed_tools
                        result = ControlController(database, provider).run(
                            action_message,
                            now=self.now,
                            require_action=True,
                            allowed_tools=action_tools,
                        )
                elif result is None:
                    # Conversation output is deliberately irrelevant to DB
                    # scoring; still run it through the false-success guard.
                    provider.request_count += 1
                    visible = safe_chat_output(
                        "Okay.", committed_action=False
                    )
                    continue
                if isinstance(result, ControlResult):
                    visible = result.reply
                    save_references(database, session_id, result.references)
                    if result.undo is not None:
                        undo.publish(result.undo)
                    if result.proposal is not None:
                        save_action_confirmation(
                            database,
                            session_id,
                            result.proposal,
                            now=self.now,
                            destructive=result.proposal.tool == "delete_event",
                        )
            pending = load_pending(database, session_id, now=self.now)
            state = _database_snapshot(database)
            failures = self._compare(
                case,
                route_name,
                exposed,
                provider.request_count,
                visible,
                state,
                pending.intent_type if pending else "",
                bool(undo.latest and undo.latest.available),
            )
            return TranscriptOutcome(
                case_id=case.case_id,
                passed=not failures,
                checks_passed=7 - len(failures),
                checks_total=7,
                provider_requests=provider.request_count,
                route=route_name,
                actions_exposed=exposed,
                visible_result=visible,
                database_state=state,
                pending_state=pending.intent_type if pending else "",
                undo_available=bool(undo.latest and undo.latest.available),
                failures=tuple(failures),
            )
        except (ControlError, ProviderError, ValueError, KeyError) as exc:
            state = _database_snapshot(database)
            pending = load_pending(database, session_id, now=self.now)
            failures = self._compare(
                case,
                route_name,
                exposed,
                provider.request_count,
                str(exc),
                state,
                pending.intent_type if pending else "",
                bool(undo.latest and undo.latest.available),
            )
            return TranscriptOutcome(
                case.case_id,
                not failures,
                7 - len(failures),
                7,
                provider.request_count,
                route_name,
                exposed,
                str(exc),
                state,
                pending.intent_type if pending else "",
                bool(undo.latest and undo.latest.available),
                tuple(failures),
            )
        finally:
            database.close()

    @staticmethod
    def _seed(
        database: Database,
        setup: dict[str, tuple[dict[str, Any], ...]],
    ) -> None:
        for values in setup.get("projects", ()):
            database.create_project(**values)
        for values in setup.get("notes", ()):
            database.create_note(**values)
        for values in setup.get("habits", ()):
            database.create_habit(**values)
        for values in setup.get("events", ()):
            if "when" in values:
                start = datetime.fromisoformat(str(values["when"]))
                database.create_event(
                    str(values["title"]),
                    start,
                    start
                    + timedelta(
                        minutes=int(values.get("duration_minutes", 60))
                    ),
                )
            else:
                database.create_event(**values)

    @staticmethod
    def _compare(
        case: TranscriptCase,
        route: str,
        exposed: tuple[str, ...],
        requests: int,
        visible: str,
        state: dict[str, Any],
        pending: str,
        undo: bool,
    ) -> list[str]:
        failures: list[str] = []
        if route != case.expected_route:
            failures.append("route")
        if exposed != case.expected_actions_exposed:
            failures.append("actions")
        if requests > case.maximum_provider_requests:
            failures.append("requests")
        if case.expected_clarification and (
            case.expected_clarification not in visible
        ):
            failures.append("clarification")
        if any(
            state.get(key) != value
            for key, value in case.expected_database_state.items()
        ):
            failures.append("database")
        if case.expected_visible_result and (
            case.expected_visible_result not in visible
        ):
            failures.append("visible")
        if pending != case.expected_pending_state or undo != case.expected_undo_state:
            failures.append("pending_or_undo")
        return failures


def _database_snapshot(database: Database) -> dict[str, Any]:
    notes = database.list_notes()
    habits = database.list_habits(include_archived=True)
    projects = database.list_projects(include_archived=True)
    events = database.list_events()
    return {
        "notes_count": len(notes),
        "context_count": sum(note.is_context for note in notes),
        "habits_count": len(habits),
        "projects_count": len(projects),
        "events_count": len(events),
        "note_titles": tuple(note.title for note in notes),
        "habit_names": tuple(habit.name for habit in habits),
        "project_names": tuple(project.name for project in projects),
        "event_titles": tuple(event.title for event in events),
    }


def _call(action_name: str, **arguments: Any) -> str:
    return json.dumps(
        {"tool": action_name, "arguments": arguments},
        ensure_ascii=False,
        separators=(",", ":"),
    )
