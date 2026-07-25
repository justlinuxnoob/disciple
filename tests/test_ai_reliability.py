from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from disciple.control import (
    ActionRequest,
    ControlActionService,
    ControlController,
    ControlError,
)
from disciple.db import CalendarEventDraft, Database
from disciple.local_intents import (
    RetryAction,
    handle_local_intent,
    project_candidate_from_chat,
    remember_candidate_from_chat,
    save_rate_limited_intent,
    save_action_confirmation,
)
from disciple.pending import load_pending, new_pending, save_pending
from disciple.prompts import safe_chat_output
from disciple.provider import (
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
)
from disciple.references import load_references, save_references
from disciple.routing import ACTION, route_message
from disciple.settings import (
    AppSettings,
    chat_capable_models,
    load_settings,
    model_deprecation_warning,
    save_settings,
)


ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 25, 12, 0, tzinfo=ZONE)


def send(
    database: Database,
    session_id: int,
    message: str,
):
    database.add_chat_message(session_id, "user", message)
    return handle_local_intent(
        database,
        session_id,
        message,
        now=NOW,
        references=load_references(database, session_id),
    )


def test_exact_memory_request_commits_visible_context_immediately() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()

    result = send(
        database, session_id, "hey can you remember that i like chocolate"
    )

    assert result is not None and result.changed
    assert result.rounds == 0
    assert result.undo is not None
    assert result.reply == "Remembered that you like chocolate."
    notes = database.list_notes(context_only=True)
    assert len(notes) == 1
    assert notes[0].is_context and notes[0].use_as_context
    assert notes[0].body == "I like chocolate."
    result.undo.apply(database)
    assert database.list_notes(context_only=True) == []
    database.close()


def test_assistant_memory_question_then_yes_executes_without_provider() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    user = "I like chocolate."
    assistant = "Should I remember that for future conversations?"
    database.add_chat_message(session_id, "user", user)
    database.add_chat_message(session_id, "assistant", assistant)

    pending = remember_candidate_from_chat(
        database, session_id, user, assistant, now=NOW
    )
    assert pending is not None
    assert load_pending(database, session_id, now=NOW) is not None

    result = send(database, session_id, "yes")

    assert result is not None and result.changed and result.rounds == 0
    assert "Remembered" in result.reply
    assert len(database.list_notes(context_only=True)) == 1
    assert load_pending(database, session_id, now=NOW) is None
    database.close()


def test_project_and_40_hour_schedule_transcript_is_local_and_transactional() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()

    project = send(
        database,
        session_id,
        "i am starting a project called NEO about minecraft movies",
    )
    assert project is not None and project.changed and project.rounds == 0
    assert len(database.list_projects()) == 1
    neo = database.list_projects()[0]
    assert neo.name == "NEO"
    assert neo.description == "minecraft movies"

    question = send(
        database,
        session_id,
        "i want to plan to work on this project next week, "
        "schedule 40 hours of work time",
    )
    assert question is not None and not question.changed
    assert question.reply == (
        "How should I spread the 40 hours—weekdays, or include the weekend?"
    )
    pending = load_pending(database, session_id, now=NOW)
    assert pending is not None
    assert pending.intent_type == "schedule_distribution"
    assert pending.arguments["project_id"] == neo.id
    assert pending.arguments["total_minutes"] == 2_400

    scheduled = send(database, session_id, "I trust you, do it")
    assert scheduled is not None and scheduled.changed
    assert scheduled.rounds == 0
    assert scheduled.reply == (
        "Scheduled 40 hours for NEO next week, Monday through Friday."
    )
    events = database.list_events()
    assert len(events) == 5
    assert sum(
        int((event.end_datetime - event.start_datetime).total_seconds() // 60)
        for event in events
    ) == 2_400
    assert {event.start_datetime.date().isoformat() for event in events} == {
        "2026-07-27",
        "2026-07-28",
        "2026-07-29",
        "2026-07-30",
        "2026-07-31",
    }

    assert scheduled.undo is not None
    scheduled.undo.apply(database)
    assert database.list_events() == []
    database.close()


def test_assistant_project_confirmation_then_yes_creates_exactly_one() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    user = "I am starting a project called NEO about Minecraft movies."
    assistant = "Should I create a project called NEO?"
    database.add_chat_message(session_id, "user", user)
    database.add_chat_message(session_id, "assistant", assistant)
    assert project_candidate_from_chat(
        database, session_id, user, assistant, now=NOW
    ) is not None

    result = send(database, session_id, "yes")

    assert result is not None and result.changed and result.rounds == 0
    assert [project.name for project in database.list_projects()] == ["NEO"]
    assert database.list_projects()[0].description == "Minecraft movies"
    assert load_pending(database, session_id, now=NOW) is None
    database.close()


def test_repeating_schedule_does_not_duplicate_events() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    send(database, session_id, "create a project called NEO")
    request = "schedule 40 hours on NEO next week"

    send(database, session_id, request)
    first = send(database, session_id, "weekdays")
    assert first is not None and first.changed
    assert len(database.list_events()) == 5

    send(database, session_id, request)
    repeated = send(database, session_id, "put it in my calendar")
    assert repeated is not None and not repeated.changed
    assert len(database.list_events()) == 5
    assert "already scheduled" in repeated.reply.lower()
    database.close()


def test_you_didnt_verifies_the_entire_persisted_batch() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    send(database, session_id, "create a project called NEO")
    send(database, session_id, "schedule 40 hours on NEO next week")
    scheduled = send(database, session_id, "weekdays")
    assert scheduled is not None and scheduled.changed
    save_references(database, session_id, scheduled.references)

    verified = send(database, session_id, "you didn't")
    assert verified is not None
    assert verified.reply == (
        "I checked the calendar: all 5 scheduled events are saved."
    )

    database.delete_event(database.list_events()[0].id)
    missing = send(database, session_id, "you didn't")
    assert missing is not None
    assert "complete schedule is not in the calendar" in missing.reply
    database.close()


def test_ambiguous_project_selection_first_one_resumes_schedule() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    database.create_project("NEO")
    database.create_project("Garden")

    choice = send(
        database, session_id, "Schedule 10 hours of work next week."
    )
    assert choice is not None and "1)" in choice.reply and "2)" in choice.reply
    assert load_pending(database, session_id, now=NOW).intent_type == (
        "ambiguous_record_selection"
    )

    distribution = send(database, session_id, "the first one")
    assert distribution is not None and "How should I spread" in distribution.reply
    assert load_pending(database, session_id, now=NOW).intent_type == (
        "schedule_distribution"
    )

    scheduled = send(database, session_id, "I trust you")
    assert scheduled is not None and scheduled.changed
    assert len(database.list_events()) == 5
    assert all(event.project_name == "Garden" for event in database.list_events())
    database.close()


def test_calendar_request_never_falls_back_to_note_on_weak_output() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    send(database, session_id, "create a project called NEO")
    result = send(
        database,
        session_id,
        "I need to work 40 hours on NEO next week.",
    )
    assert result is not None
    assert database.list_notes() == []
    assert load_pending(database, session_id, now=NOW).intent_type == (
        "schedule_distribution"
    )
    database.close()


@pytest.mark.parametrize(
    ("unsafe", "expected"),
    [
        (
            "Created project NEO.",
            "No organizer change was committed by that response.",
        ),
        (
            "I'll remember that you like chocolate.",
            "No organizer change was committed by that response.",
        ),
        (
            "I do not have permission to create projects.",
            "Disciple can manage its own notes, projects, habits, calendar",
        ),
    ],
)
def test_normal_chat_cannot_show_false_success_or_capability_refusal(
    unsafe: str, expected: str
) -> None:
    assert expected in safe_chat_output(unsafe)


def test_calendar_statement_and_single_event_still_work() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()

    result = send(
        database, session_id, "This Sunday I have a meeting at 7 AM."
    )

    assert result is not None and result.changed and result.rounds == 0
    event = database.list_events()[0]
    assert event.title == "meeting"
    assert event.start_datetime.isoformat(timespec="minutes") == (
        "2026-07-26T07:00+03:00"
    )
    database.close()


def test_am_pm_pending_keeps_original_event_arguments() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()

    question = send(database, session_id, "Schedule gym Friday at 6.")
    assert question is not None
    assert question.reply == "What time did you mean—AM or PM?"
    pending = load_pending(database, session_id, now=NOW)
    assert pending is not None and pending.intent_type == "am_pm_clarification"

    result = send(database, session_id, "AM")
    assert result is not None and result.changed and result.rounds == 0
    assert database.list_events()[0].start_datetime.hour == 6
    assert load_pending(database, session_id, now=NOW) is None
    database.close()


def test_missing_event_time_then_make_it_7_preserves_event() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()

    question = send(database, session_id, "Add dentist Friday.")
    assert question is not None and question.reply == "What time should I use?"
    assert load_pending(database, session_id, now=NOW).intent_type == (
        "missing_event_time"
    )

    period = send(database, session_id, "make it 7")
    assert period is not None and period.reply == "Did you mean AM or PM?"
    assert load_pending(database, session_id, now=NOW).intent_type == (
        "am_pm_clarification"
    )

    result = send(database, session_id, "PM")
    assert result is not None and result.changed
    event = database.list_events()[0]
    assert event.title == "dentist"
    assert event.start_datetime.hour == 19
    database.close()


def test_pending_cancellation_and_expiry_make_no_write() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    send(database, session_id, "create a project called NEO")
    send(database, session_id, "schedule 40 hours on NEO next week")

    cancelled = send(database, session_id, "actually cancel")
    assert cancelled is not None and not cancelled.changed
    assert database.list_events() == []
    assert load_pending(database, session_id, now=NOW) is None

    expired = new_pending(
        "remember_preference",
        {
            "title": "Preference",
            "body": "I like chocolate.",
            "always_include": True,
        },
        missing_field="confirmation",
        requested_decision="yes_or_no",
        session_id=session_id,
        now=NOW - timedelta(hours=2),
        ttl=timedelta(minutes=1),
    )
    save_pending(database, expired)
    assert load_pending(database, session_id, now=NOW) is None
    assert database.list_notes(context_only=True) == []
    database.close()


def test_destructive_confirmation_yes_executes_validated_local_action() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    event = database.create_event(
        "Dentist",
        NOW + timedelta(days=3),
        NOW + timedelta(days=3, hours=1),
    )
    prepared = ControlActionService(database).handle(
        ActionRequest("delete_event", {"event_id": event.id}),
        now=NOW,
    )
    assert prepared.proposal is not None
    save_action_confirmation(
        database,
        session_id,
        prepared.proposal,
        now=NOW,
        destructive=True,
    )

    result = send(database, session_id, "yes")

    assert result is not None and result.changed and result.rounds == 0
    assert database.list_events() == []
    assert load_pending(database, session_id, now=NOW) is None
    database.close()


def test_calendar_batch_rolls_back_all_events_when_one_insert_fails() -> None:
    database = Database(":memory:")
    database.connection.execute(
        """
        CREATE TRIGGER reject_second_batch_event
        BEFORE INSERT ON calendar_events
        WHEN NEW.title = 'Reject me'
        BEGIN
            SELECT RAISE(ABORT, 'simulated failure');
        END
        """
    )
    drafts = [
        CalendarEventDraft(
            "First",
            NOW + timedelta(days=2),
            NOW + timedelta(days=2, hours=1),
        ),
        CalendarEventDraft(
            "Reject me",
            NOW + timedelta(days=3),
            NOW + timedelta(days=3, hours=1),
        ),
    ]

    with pytest.raises(Exception, match="simulated failure"):
        database.create_event_batch(drafts)
    assert database.list_events() == []
    database.close()


def test_wrong_note_action_for_calendar_is_repaired_or_rejected() -> None:
    class WeakProvider:
        configured = True

        def __init__(self) -> None:
            self.calls = 0

        def chat(self, messages):
            raise AssertionError

        def control(self, messages):
            self.calls += 1
            return json.dumps(
                {
                    "tool": "create_note",
                    "arguments": {"title": "Meeting", "body": "Friday at 7"},
                }
            )

    database = Database(":memory:")
    provider = WeakProvider()
    with pytest.raises(ControlError, match="No changes"):
        ControlController(database, provider).run(
            "Add a meeting Friday at 7 PM.",
            now=NOW,
            require_action=True,
            allowed_tools=("create_event",),
        )
    assert provider.calls == 2
    assert database.list_notes() == []
    assert database.list_events() == []
    database.close()


def test_rate_limit_preserves_goal_without_retry_or_write() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    save_rate_limited_intent(
        database,
        session_id,
        "Create a project called NEO.",
        ("create_project",),
        now=NOW,
    )

    pending = load_pending(database, session_id, now=NOW)
    assert pending is not None and pending.intent_type == "retry_action"
    assert database.list_projects() == []
    retry = send(database, session_id, "retry")
    assert retry == RetryAction(
        "Create a project called NEO.", ("create_project",)
    )
    assert database.list_projects() == []
    database.close()


def test_controller_never_loops_or_writes_on_rate_limit() -> None:
    class LimitedProvider:
        configured = True

        def __init__(self) -> None:
            self.calls = 0

        def chat(self, messages):
            raise AssertionError

        def control(self, messages):
            self.calls += 1
            raise ProviderError("limited", kind="rate_limit")

    database = Database(":memory:")
    provider = LimitedProvider()

    with pytest.raises(ProviderError) as error:
        ControlController(database, provider).run(
            "Create a project called NEO.",
            now=NOW,
            require_action=True,
            allowed_tools=("create_project",),
        )

    assert error.value.kind == "rate_limit"
    assert provider.calls == 1
    assert database.list_projects() == []
    database.close()


def test_native_tool_call_uses_required_choice_and_zero_temperature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": None,
                                "tool_calls": [
                                    {
                                        "function": {
                                            "name": "create_project",
                                            "arguments": '{"name":"NEO"}',
                                        }
                                    }
                                ],
                            }
                        }
                    ]
                }
            ).encode()

    def open_request(request, timeout):
        captured.update(json.loads(request.data))
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", open_request)
    provider = OpenAICompatibleProvider(
        ProviderConfig(
            "https://api.groq.com/openai/v1",
            "secret",
            "openai/gpt-oss-20b",
            provider_type="groq",
        )
    )
    output = provider.control_action(
        [{"role": "user", "content": "Create NEO"}],
        [
            {
                "type": "function",
                "function": {
                    "name": "create_project",
                    "description": "Create one project.",
                    "parameters": {
                        "type": "object",
                        "properties": {"name": {"type": "string"}},
                        "required": ["name"],
                        "additionalProperties": False,
                    },
                },
            }
        ],
    )

    assert json.loads(output) == {
        "tool": "create_project",
        "arguments": {"name": "NEO"},
    }
    assert captured["tool_choice"] == "required"
    assert captured["temperature"] == 0
    assert len(captured["tools"]) == 1


def test_compound_models_do_not_receive_custom_local_tools() -> None:
    provider = OpenAICompatibleProvider(
        ProviderConfig(
            "https://api.groq.com/openai/v1",
            "secret",
            "groq/compound-mini",
            provider_type="groq",
        )
    )
    assert not provider.supports_native_tools


def test_recommended_default_does_not_overwrite_existing_llama_selection() -> None:
    database = Database(":memory:")
    save_settings(
        database,
        AppSettings(model="llama-3.1-8b-instant"),
    )
    assert load_settings(database).model == "llama-3.1-8b-instant"
    # Disciple never hides a model the provider still lists, and it makes no
    # unverified retirement claim of its own.
    assert model_deprecation_warning("llama-3.1-8b-instant") == ""
    assert chat_capable_models(["llama-3.1-8b-instant"]) == [
        "llama-3.1-8b-instant"
    ]
    assert chat_capable_models(
        ["llama-3.1-8b-instant"],
        on_date=(NOW + timedelta(days=365)).date(),
    ) == ["llama-3.1-8b-instant"]
    database.close()


@pytest.mark.parametrize(
    "message",
    [
        "remember that I prefer tea",
        "create a project called NEO",
        "make this a habit every day",
        "save this as a note",
        "archive the NEO project",
        "delete the dentist event",
        "move it to 7 PM",
        "mark Reading complete",
    ],
)
def test_clear_organizer_language_never_routes_to_normal_chat(
    message: str,
) -> None:
    assert route_message(message).route == ACTION


def test_compact_small_model_eval_set_routes_deterministically() -> None:
    cases = json.loads(
        (
            Path(__file__).parent
            / "fixtures"
            / "ai_behavior_eval.json"
        ).read_text(encoding="utf-8")
    )
    assert len(cases) >= 40
    assert {
        "conversation",
        "memory",
        "notes",
        "habits",
        "projects",
        "calendar",
        "today",
        "follow_up",
        "ambiguity",
        "undo",
        "destructive",
    } <= {case["category"] for case in cases}
    for case in cases:
        assert route_message(case["prompt"]).route == case["route"], case
