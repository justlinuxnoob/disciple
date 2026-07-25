from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from disciple.control import (
    ActionRequest,
    ControlActionService,
    ControlController,
    ControlError,
)
from disciple.daily_context import build_daily_snapshot
from disciple.db import Database
from disciple.references import (
    RecentReference,
    clear_references,
    load_references,
    save_references,
)
from disciple.routing import ACTION, AMBIGUOUS, GROUNDED_CHAT, UNDO, route_message
from disciple.workflows import FollowUp, execute_bounded_workflow


ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 25, 12, 0, tzinfo=ZONE)


class FakeProvider:
    configured = True

    def __init__(self, output: str) -> None:
        self.output = output

    def chat(self, messages):
        raise AssertionError

    def control(self, messages):
        return self.output


def action(tool: str, **arguments: object) -> str:
    return json.dumps({"tool": tool, "arguments": arguments})


@pytest.mark.parametrize(
    ("message", "route", "tool"),
    [
        ("add reading everyday", ACTION, "create_habit"),
        (
            "Add Reading every weekday as a non-negotiable.",
            ACTION,
            "create_habit",
        ),
        (
            "Make a 20-minute workout a habit every Monday, Wednesday, and Friday.",
            ACTION,
            "create_habit",
        ),
        ("Make it non-negotiable.", ACTION, "update_habit"),
        ("Link Weekly Focus to it.", ACTION, "update_note"),
        ("Actually undo that.", UNDO, None),
        ("Delete the dentist appointment.", ACTION, "delete_event"),
        (
            "What should I focus on today based on my calendar, habits, "
            "projects, notes, and what you know about me?",
            GROUNDED_CHAT,
            None,
        ),
    ],
)
def test_novice_week_requests_take_the_expected_path(
    message: str, route: str, tool: str | None
) -> None:
    routed = route_message(message)
    assert routed.route == route
    if tool is not None:
        assert tool in routed.allowed_tools


def test_ambiguous_shorthand_asks_a_human_question() -> None:
    routed = route_message("put gym friday 6")
    assert routed.route == AMBIGUOUS
    assert routed.clarification == "What time did you mean—AM or PM?"
    assert route_message("Schedule gym Friday at 6.").route == AMBIGUOUS


def test_project_creation_and_note_link_are_one_undoable_workflow() -> None:
    database = Database(":memory:")
    note = database.create_note("Weekly Focus", "Choose three priorities.")
    before = database.get_note(note.id)

    result = execute_bounded_workflow(
        database,
        "Create a project called Personal Reset and link the Weekly Focus note to it.",
        (),
        now=NOW,
    )

    assert result is not None and not isinstance(result, FollowUp)
    assert result.changed and result.undo is not None
    assert result.reply == (
        "Created project “Personal Reset” and linked “Weekly Focus” to it."
    )
    assert len(database.list_projects()) == 1
    assert database.get_note(note.id).project_name == "Personal Reset"

    result.undo.apply(database)
    assert database.list_projects() == []
    assert database.get_note(note.id) == before
    database.close()


def test_repeating_compound_request_does_not_duplicate_data() -> None:
    database = Database(":memory:")
    database.create_note("Weekly Focus")
    request = (
        "Create a project called Personal Reset and link the Weekly Focus "
        "note to it."
    )
    first = execute_bounded_workflow(database, request, (), now=NOW)
    second = execute_bounded_workflow(database, request, (), now=NOW)

    assert first is not None and first.changed
    assert second is not None and not second.changed
    assert "already linked" in second.reply
    assert len(database.list_projects()) == 1
    assert len(database.list_notes()) == 1
    database.close()


def test_compound_workflow_clarifies_duplicate_note_names_without_writing() -> None:
    database = Database(":memory:")
    database.create_note("Weekly Focus", "First")
    database.create_note("Weekly Focus", "Second")

    result = execute_bounded_workflow(
        database,
        "Create a project called Personal Reset and link Weekly Focus to it.",
        (),
        now=NOW,
    )

    assert result is not None and not result.changed
    assert result.reply == (
        "I found 2 notes called “Weekly Focus”. Which one did you mean?"
    )
    assert database.list_projects() == []
    database.close()


def test_failed_second_compound_step_rolls_back_the_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(":memory:")
    database.create_note("Weekly Focus")

    def fail_update(*args, **kwargs):
        raise ValueError("simulated save failure")

    monkeypatch.setattr(database, "update_note", fail_update)
    with pytest.raises(ValueError, match="simulated"):
        execute_bounded_workflow(
            database,
            "Create a project called Personal Reset and link Weekly Focus to it.",
            (),
            now=NOW,
        )
    assert database.list_projects() == []
    assert len(database.list_notes()) == 1
    database.close()


def test_short_follow_up_uses_private_recent_habit_reference() -> None:
    database = Database(":memory:")
    session = database.create_chat_session()
    habit = database.create_habit("Workout")
    save_references(
        database,
        session.id,
        (RecentReference("habit", habit.id, habit.name),),
    )
    references = load_references(database, session.id)

    follow_up = execute_bounded_workflow(
        database,
        "Make it non-negotiable.",
        references,
        now=NOW,
    )
    assert isinstance(follow_up, FollowUp)
    result = ControlController(
        database,
        FakeProvider(
            action(
                "update_habit",
                name="Workout",
                non_negotiable=True,
            )
        ),
    ).run(
        follow_up.message,
        now=NOW,
        require_action=True,
        allowed_tools=follow_up.allowed_tools,
    )
    assert result.changed
    assert database.get_habit(habit.id).non_negotiable
    result.undo.apply(database)
    assert not database.get_habit(habit.id).non_negotiable

    weekdays = execute_bounded_workflow(
        database,
        "make that only weekdays actually",
        references,
        now=NOW,
    )
    assert isinstance(weekdays, FollowUp)
    changed = ControlController(
        database,
        FakeProvider(
            action("update_habit", name="Workout", schedule="weekdays")
        ),
    ).run(
        weekdays.message,
        now=NOW,
        require_action=True,
        allowed_tools=weekdays.allowed_tools,
    )
    assert database.get_habit(habit.id).weekdays == (0, 1, 2, 3, 4)
    database.close()


def test_short_follow_up_links_note_to_recent_project() -> None:
    database = Database(":memory:")
    project = database.create_project("Personal Reset")
    note = database.create_note("Weekly Focus")
    follow_up = execute_bounded_workflow(
        database,
        "Link Weekly Focus to it.",
        (RecentReference("project", project.id, project.name),),
        now=NOW,
    )

    assert follow_up is not None and not isinstance(follow_up, FollowUp)
    assert follow_up.changed and follow_up.undo is not None
    assert database.get_note(note.id).project_id == project.id
    follow_up.undo.apply(database)
    assert database.get_note(note.id).project_id is None
    database.close()


def test_one_safe_casual_habit_match_works_but_duplicates_clarify() -> None:
    database = Database(":memory:")
    workout = database.create_habit("20-minute workout")
    service = ControlActionService(database)
    completed = service.handle(
        ActionRequest("complete_habit", {"name": "my workout"}),
        now=NOW,
    )
    assert completed.changed
    assert database.is_habit_complete(workout.id, NOW.date())

    database.create_habit("Evening workout")
    with pytest.raises(ControlError, match="Which one did you mean"):
        ControlController(
            database,
            FakeProvider(
                action("complete_habit", name="my workout")
            ),
        ).run(
            "Mark my workout done.",
            now=NOW,
            require_action=True,
            allowed_tools=("complete_habit",),
        )
    database.close()


def test_clearing_recent_reference_after_undo_does_not_reuse_older_item() -> None:
    database = Database(":memory:")
    session = database.create_chat_session()
    habit = database.create_habit("Workout")
    save_references(
        database,
        session.id,
        (RecentReference("habit", habit.id, habit.name),),
    )
    clear_references(database, session.id)
    assert load_references(database, session.id) == ()
    database.close()


def test_short_event_time_correction_keeps_the_existing_day_and_meridiem() -> None:
    database = Database(":memory:")
    event = database.create_event(
        "Gym",
        datetime(2026, 7, 31, 18, 0, tzinfo=ZONE),
        datetime(2026, 7, 31, 19, 0, tzinfo=ZONE),
    )
    follow_up = execute_bounded_workflow(
        database,
        "wait make it 7",
        (RecentReference("event", event.id, event.title),),
        now=NOW,
    )
    assert isinstance(follow_up, FollowUp)
    result = ControlController(
        database,
        FakeProvider(
            action("update_event", event_title="Gym", when="7:00 PM")
        ),
    ).run(
        follow_up.message,
        now=NOW,
        require_action=True,
        allowed_tools=follow_up.allowed_tools,
    )
    moved = database.get_event(event.id)
    assert moved.start_datetime.date() == event.start_datetime.date()
    assert (moved.start_datetime.hour, moved.start_datetime.minute) == (19, 0)
    result.undo.apply(database)
    assert database.get_event(event.id) == event
    database.close()


def test_calendar_deletion_waits_for_explicit_confirmation() -> None:
    database = Database(":memory:")
    event = database.create_event(
        "Dentist",
        NOW + timedelta(days=3),
        NOW + timedelta(days=3, hours=1),
    )
    service = ControlActionService(database)

    pending = service.handle(
        ActionRequest("delete_event", {"event_title": "Dentist"}),
        now=NOW,
    )

    assert not pending.changed
    assert pending.proposal is not None
    assert database.get_event(event.id) == event
    committed = service.confirm(pending.proposal)
    assert committed.changed and committed.undo is None
    assert committed.message == "Deleted “Dentist”."
    assert database.list_events() == []
    database.close()


def test_daily_recommendation_snapshot_is_read_only_and_bounded() -> None:
    database = Database(":memory:")
    database.create_habit("Workout")
    database.create_project("Personal Reset")
    database.create_note("Weekly Focus", "Keep the week simple.")
    database.create_event(
        "Dentist",
        NOW + timedelta(hours=2),
        NOW + timedelta(hours=3),
    )
    before = database.connection.total_changes

    snapshot = build_daily_snapshot(database, NOW)

    assert "Workout (due)" in snapshot
    assert "Dentist at 14:00" in snapshot
    assert "Personal Reset" in snapshot
    # Ordinary private notes must never leak into model prompts.
    assert "Weekly Focus" not in snapshot
    assert database.connection.total_changes == before
    database.close()
