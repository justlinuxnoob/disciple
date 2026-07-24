from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.control import (
    ActionRequest,
    ActionValidationError,
    ControlActionService,
    ControlController,
    ControlError,
    parse_action_output,
)
from disciple.db import Database


ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 24, 12, 0, tzinfo=ZONE)


class FakeProvider:
    configured = True

    def __init__(self, responses: list[str]) -> None:
        self.responses = iter(responses)
        self.calls = 0

    def chat(self, messages: list[dict[str, str]]) -> str:
        raise AssertionError("Control must not call chat().")

    def control(self, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        return next(self.responses)


def action(tool: str, **arguments: object) -> str:
    return json.dumps({"tool": tool, "arguments": arguments})


def test_action_validation_rejects_unknown_fields_and_wrong_types() -> None:
    with pytest.raises(ActionValidationError, match="unknown fields"):
        parse_action_output(action("get_today", extra=True))
    with pytest.raises(ActionValidationError, match="positive integer"):
        parse_action_output(action("complete_habit", habit_id=0))
    with pytest.raises(ActionValidationError, match="Unknown"):
        parse_action_output(action("execute_command", command="pwd"))


def test_malformed_action_gets_one_repair_and_cannot_change_data() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            '{"tool":"create_note","arguments":',
            '{"tool":"create_note","arguments":',
        ]
    )

    with pytest.raises(ControlError, match="No changes"):
        ControlController(database, provider).run("Save a note", now=NOW)

    assert database.list_notes() == []
    assert provider.calls == 2
    database.close()


def test_valid_repair_returns_deterministic_local_read_result() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            "```json\n{}\n```",
            action("get_today"),
        ]
    )

    result = ControlController(database, provider).run(
        "What do I have today?", now=NOW
    )

    assert "Habits: none due" in result.reply
    assert result.rounds == 1
    assert provider.calls == 2
    database.close()


def test_calendar_write_executes_and_exposes_undo_with_resolved_time() -> None:
    database = Database(":memory:")
    service = ControlActionService(database)
    request = ActionRequest(
        "create_event",
        {
            "title": "Dentist",
            "when": "next Tuesday at 2 PM",
            "duration_minutes": 60,
        },
    )

    outcome = service.handle(request, now=NOW)

    assert outcome.changed
    assert outcome.undo is not None
    assert "Tuesday, July 28 at 2:00 PM–3:00 PM" in outcome.message
    assert database.list_events()[0].title == "Dentist"
    outcome.undo.apply(database)
    assert database.list_events() == []
    database.close()


def test_explicit_personal_context_saves_automatically_with_undo() -> None:
    database = Database(":memory:")
    outcome = ControlActionService(database).handle(
        ActionRequest(
            "create_context_note",
            {
                "title": "Workout preference",
                "body": "I prefer evening workouts.",
                "always_include": True,
            },
        ),
        now=NOW,
    )

    assert outcome.changed
    assert outcome.undo is not None
    assert database.list_notes()[0].always_include
    assert database.list_notes()[0].is_context
    outcome.undo.apply(database)
    assert database.list_notes() == []
    database.close()


def test_note_and_today_completion_execute_automatically_with_undo() -> None:
    database = Database(":memory:")
    service = ControlActionService(database)
    note = service.handle(
        ActionRequest(
            "create_note",
            {"title": "Idea", "body": "Keep the controller small."},
        ),
        now=NOW,
    )
    habit = database.create_habit("Gym")
    completion = service.handle(
        ActionRequest("complete_habit", {"habit_id": habit.id}),
        now=NOW,
    )

    assert note.changed and note.undo is not None
    assert completion.changed and completion.undo is not None
    assert database.list_notes()[0].title == "Idea"
    assert database.is_habit_complete(habit.id, NOW.date())
    completion.undo.apply(database)
    note.undo.apply(database)
    assert not database.is_habit_complete(habit.id, NOW.date())
    assert database.list_notes() == []
    database.close()


def test_controller_executes_only_one_action_round() -> None:
    database = Database(":memory:")
    provider = FakeProvider([action("get_today")] * 5)

    result = ControlController(database, provider).run("Keep going", now=NOW)

    assert result.rounds == 1
    assert provider.calls == 1
    database.close()


def test_seven_practical_control_commands_end_to_end() -> None:
    database = Database(":memory:")
    project = database.create_project("Disciple")
    remember = ControlController(
        database,
        FakeProvider(
            [
                action(
                    "create_context_note",
                    title="Workout preference",
                    body="I prefer evening workouts.",
                )
            ]
        ),
    ).run("Remember that I prefer evening workouts.", now=NOW)
    assert remember.changed and remember.undo is not None

    create_habit = ControlController(
        database,
        FakeProvider(
            [
                action(
                    "create_habit",
                    name="Gym",
                    schedule="every Monday, Wednesday, and Friday",
                    non_negotiable=True,
                )
            ]
        ),
    ).run(
        "Add gym every Monday, Wednesday, and Friday as a non-negotiable.",
        now=NOW,
    )
    assert create_habit.changed
    habit_id = database.list_habits()[0].id

    today = ControlController(
        database,
        FakeProvider([action("get_today"), "You have Gym due today."]),
    ).run("What do I have today?", now=NOW)
    assert "Habits: Gym" in today.reply

    create_event = ControlController(
        database,
        FakeProvider(
            [
                action(
                    "create_event",
                    title="Dentist",
                    when="next Tuesday at 2 PM",
                    duration_minutes=60,
                )
            ]
        ),
    ).run(
        "Add a dentist appointment next Tuesday at 2 PM for one hour.",
        now=NOW,
    )
    assert create_event.changed
    event_id = database.list_events()[0].id

    save_idea = ControlController(
        database,
        FakeProvider(
            [
                action(
                    "create_note",
                    title="Controller idea",
                    body="Keep actions small.",
                    project_id=project.id,
                )
            ]
        ),
    ).run("Save this idea under my Disciple project.", now=NOW)
    assert save_idea.changed
    assert database.list_project_notes(project.id)[0].title == "Controller idea"

    move_event = ControlController(
        database,
        FakeProvider(
            [action("update_event", event_id=event_id, when="3 PM")]
        ),
    ).run("Move the dentist appointment to 3 PM.", now=NOW)
    assert move_event.changed
    assert database.get_event(event_id).start_datetime.hour == 15

    complete = ControlController(
        database,
        FakeProvider(
            [
                action("complete_habit", habit_id=habit_id),
            ]
        ),
    ).run("Mark today’s gym habit complete.", now=NOW)
    assert complete.changed
    assert database.is_habit_complete(habit_id, NOW.date())
    assert database.list_notes("evening")[0].use_as_context
    database.close()
