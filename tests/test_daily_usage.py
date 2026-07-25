from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.calendar_model import month_cells
from disciple.action_policy import replaces_substantial_content
from disciple.context import ContextBuilder
from disciple.control import (
    ACTION_SCHEMAS,
    ActionRequest,
    ControlActionService,
    ControlController,
)
from disciple.db import Database
from disciple.prompts import chat_system_prompt
from disciple.routing import ACTION, UNDO, route_message
from disciple.undo import UndoAction, UndoManager, UndoUnavailable


ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 25, 12, 0, tzinfo=ZONE)


class FakeProvider:
    configured = True

    def __init__(self, response: str) -> None:
        self.response = response
        self.messages: list[dict[str, str]] = []
        self.calls = 0

    def chat(self, messages):
        raise AssertionError

    def control(self, messages):
        self.calls += 1
        self.messages = messages
        return self.response


def action(tool: str, **arguments: object) -> str:
    return json.dumps({"tool": tool, "arguments": arguments})


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        ("Save this conversation as a note.", "create_conversation_note"),
        ("Remember that evenings work best for me.", "save_context_note"),
        ("Stop showing Reading for now.", "archive_habit"),
        ("Bring Reading back.", "restore_habit"),
        ("Mark Reading done.", "complete_habit"),
        ("What is on my calendar tomorrow?", "list_events"),
        ("Schedule stretching tomorrow at 7 PM.", "create_event"),
        ("Add dentist next Tuesday at 2 PM.", "create_event"),
        ("Add the routine as a project note.", "create_conversation_note"),
    ],
)
def test_natural_daily_requests_route_to_small_actions(
    message: str, tool: str
) -> None:
    routed = route_message(message)
    assert routed.route == ACTION
    assert tool in routed.allowed_tools


def test_natural_undo_phrase_uses_latest_local_inverse() -> None:
    database = Database(":memory:")
    note = database.create_note("Temporary")
    manager = UndoManager(database)
    undo = manager.publish(
        UndoAction(
            "saving a note",
            lambda current: current.delete_note(note.id),
        )
    )

    assert route_message("Undo that.").route == UNDO
    assert manager.undo_latest() == "Undid saving a note."
    assert database.list_notes() == []
    with pytest.raises(UndoUnavailable):
        manager.undo(undo)
    database.close()


def test_note_edit_undo_restores_exact_previous_state() -> None:
    database = Database(":memory:")
    project = database.create_project("Disciple")
    note = database.create_note("Before", "Original", project_id=project.id)
    before = database.get_note(note.id)
    database.update_note(note.id, "After", "Changed", "new", project_id=None)
    undo = UndoAction(
        "editing the note",
        lambda current: current.restore_note(before),
    )

    undo.apply(database)

    assert database.get_note(note.id) == before
    with pytest.raises(UndoUnavailable):
        undo.apply(database)
    database.close()


def test_domain_edits_undo_to_the_exact_committed_state() -> None:
    database = Database(":memory:")
    service = ControlActionService(database)
    habit = database.create_habit("Reading")
    project = database.create_project("Disciple", "Original")
    event = database.create_event(
        "Dentist",
        datetime(2026, 7, 28, 14, 0, tzinfo=ZONE),
        datetime(2026, 7, 28, 15, 0, tzinfo=ZONE),
        description="Checkup",
        project_id=project.id,
    )
    before_habit = database.get_habit(habit.id)
    before_project = database.get_project(project.id)
    before_event = database.get_event(event.id)

    habit_result = service.handle(
        ActionRequest(
            "update_habit",
            {
                "name": "Reading",
                "new_name": "Focused reading",
                "schedule": "Monday and Friday",
                "non_negotiable": True,
            },
        ),
        now=NOW,
    )
    project_result = service.handle(
        ActionRequest(
            "update_project",
            {
                "project_name": "Disciple",
                "description": "Changed",
                "status": "paused",
            },
        ),
        now=NOW,
    )
    event_result = service.handle(
        ActionRequest(
            "update_event",
            {
                "event_title": "Dentist",
                "title": "Dental checkup",
                "when": "2026-07-28 at 3 PM",
                "duration_minutes": 30,
                "description": "Changed",
            },
        ),
        now=NOW,
    )

    assert all(
        result.changed and result.undo is not None
        for result in (habit_result, project_result, event_result)
    )
    event_result.undo.apply(database)
    project_result.undo.apply(database)
    habit_result.undo.apply(database)
    assert database.get_habit(habit.id) == before_habit
    assert database.get_project(project.id) == before_project
    assert database.get_event(event.id) == before_event
    database.close()


def test_explicit_actions_commit_automatically_and_expose_undo() -> None:
    database = Database(":memory:")
    service = ControlActionService(database)

    note = service.handle(
        ActionRequest("create_note", {"title": "Ideas", "body": "One idea."}),
        now=NOW,
    )
    habit = service.handle(
        ActionRequest(
            "create_habit",
            {"name": "Reading", "schedule": "daily"},
        ),
        now=NOW,
    )
    event = service.handle(
        ActionRequest(
            "create_event",
            {
                "title": "Dentist",
                "when": "next Tuesday at 2 PM",
                "duration_minutes": 60,
            },
        ),
        now=NOW,
    )

    assert all(result.changed and result.undo for result in (note, habit, event))
    assert all(result.proposal is None for result in (note, habit, event))
    assert len(database.list_notes()) == 1
    assert len(database.list_habits()) == 1
    assert len(database.list_events()) == 1
    event.undo.apply(database)
    habit.undo.apply(database)
    note.undo.apply(database)
    assert database.list_notes() == []
    assert database.list_habits() == []
    assert database.list_events() == []
    database.close()


def test_conversation_summary_creates_one_concise_normal_project_note() -> None:
    database = Database(":memory:")
    project = database.create_project("Disciple")
    provider = FakeProvider(
        action(
            "create_conversation_note",
            title="Weekly planning decision",
            body=(
                "Summary\nUse three priorities.\n\n"
                "Decisions\nProtect morning focus time.\n\n"
                "Next steps\nChoose priorities on Monday."
            ),
            project_name="Disciple",
        )
    )
    conversation = [
        {"role": "user", "content": "I need a simpler weekly plan."},
        {"role": "assistant", "content": "Choose three priorities."},
    ]

    result = ControlController(database, provider).run(
        "Summarize what we decided and save it as a note under Disciple.",
        now=NOW,
        require_action=True,
        allowed_tools=("create_conversation_note",),
        conversation=conversation,
    )

    notes = database.list_notes()
    assert result.changed and result.undo is not None
    assert len(notes) == 1
    assert notes[0].project_id == project.id
    assert not notes[0].is_context
    assert len(notes[0].body) < 500
    assert any(
        message["content"] == "Choose three priorities."
        for message in provider.messages
    )
    result.undo.apply(database)
    assert database.list_notes() == []
    database.close()


def test_conversation_summary_strips_unwanted_markdown_before_storage() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        action(
            "create_conversation_note",
            title="Clear decision",
            body=(
                "**Summary**\n- Use one list.\n\n"
                "## Decisions\n- Keep notes readable."
            ),
        )
    )

    result = ControlController(database, provider).run(
        "Save this conversation as a note.",
        now=NOW,
        require_action=True,
        allowed_tools=("create_conversation_note",),
        conversation=[],
    )

    assert result.changed
    body = database.list_notes()[0].body
    assert "**" not in body
    assert "##" not in body
    assert body.startswith("Summary\n• Use one list.")
    database.close()


def test_explicit_context_is_visible_and_disabled_context_is_not_in_prompt() -> None:
    database = Database(":memory:")
    result = ControlActionService(database).handle(
        ActionRequest(
            "save_context_note",
            {
                "title": "Exercise preference",
                "body": "I prefer evening workouts.",
            },
        ),
        now=NOW,
    )
    note = database.list_notes(context_only=True)[0]

    assert result.changed and result.undo is not None
    assert note.is_context and note.use_as_context
    assert "Exercise preference" in ContextBuilder(database).build("workouts")

    database.update_note(
        note.id,
        note.title,
        note.body,
        note.tags,
        is_context=True,
        use_as_context=False,
        always_include=False,
    )
    disabled = database.list_notes(context_only=True)[0]
    assert disabled.is_context and not disabled.use_as_context
    assert ContextBuilder(database).build("workouts") == ""

    normal = database.update_note(
        note.id,
        note.title,
        note.body,
        note.tags,
        is_context=False,
        use_as_context=False,
        always_include=False,
    )
    assert not normal.is_context
    assert database.list_notes(context_only=True) == []
    database.close()


def test_inferred_context_instruction_asks_before_saving() -> None:
    prompt = chat_system_prompt("normal")
    assert "Should I remember that for future conversations?" in prompt
    assert "Never store" in prompt


def test_month_grid_and_selected_day_agenda_use_local_event_dates() -> None:
    database = Database(":memory:")
    first = database.create_event(
        "Dentist",
        datetime(2026, 8, 4, 14, 0, tzinfo=ZONE),
        datetime(2026, 8, 4, 15, 0, tzinfo=ZONE),
    )
    database.create_event(
        "Planning",
        datetime(2026, 8, 10, 9, 0, tzinfo=ZONE),
        datetime(2026, 8, 10, 10, 0, tzinfo=ZONE),
    )
    cells = month_cells(
        2026,
        8,
        [event.start_datetime.date() for event in database.list_events()],
        selected=date(2026, 8, 4),
    )
    dentist = next(cell for cell in cells if cell.day == date(2026, 8, 4))

    assert len(cells) == 42
    assert dentist.in_month and dentist.has_events and dentist.selected
    assert database.events_for_date(date(2026, 8, 4), ZONE) == [first]
    database.close()


def test_calendar_creation_and_undo_update_month_and_agenda_data() -> None:
    database = Database(":memory:")
    result = ControlActionService(database).handle(
        ActionRequest(
            "create_event",
            {
                "title": "Dentist",
                "when": "next Tuesday at 2 PM",
                "duration_minutes": 60,
            },
        ),
        now=NOW,
    )
    event = database.list_events()[0]
    day = event.start_datetime.date()
    before_undo = month_cells(2026, 7, [day], selected=day)
    assert next(cell for cell in before_undo if cell.day == day).has_events
    assert database.events_for_date(day, ZONE) == [event]

    result.undo.apply(database)
    after_undo = month_cells(2026, 7, [], selected=day)
    assert not next(cell for cell in after_undo if cell.day == day).has_events
    assert database.events_for_date(day, ZONE) == []
    database.close()


def test_habit_completion_archive_restore_delete_and_undo() -> None:
    database = Database(":memory:")
    habit = database.create_habit("Reading")
    completion_before = database.habit_completion_timestamp(habit.id, NOW.date())
    database.set_habit_complete(habit.id, NOW.date(), True)
    completion_undo = UndoAction(
        "completing Reading",
        lambda current: current.restore_habit_completion(
            habit.id, NOW.date(), completion_before
        ),
    )
    assert database.is_habit_complete(habit.id, NOW.date())
    completion_undo.apply(database)
    assert not database.is_habit_complete(habit.id, NOW.date())

    active = database.get_habit(habit.id)
    database.set_habit_archived(habit.id, True)
    archive_undo = UndoAction(
        "archiving Reading",
        lambda current: current.restore_habit(active),
    )
    assert database.list_habits(archived_only=True)[0].id == habit.id
    archive_undo.apply(database)
    assert database.list_habits()[0] == active

    database.set_habit_archived(habit.id, True)
    database.set_habit_archived(habit.id, False)
    assert database.list_habits()[0].id == habit.id
    database.set_habit_archived(habit.id, True)
    database.delete_habit(habit.id)
    assert database.list_habits(include_archived=True) == []
    assert {
        "delete_note",
        "delete_habit",
        "delete_project",
        "delete_event",
    }.isdisjoint(ACTION_SCHEMAS)
    database.close()


def test_success_language_contains_no_internal_action_terms() -> None:
    database = Database(":memory:")
    result = ControlActionService(database).handle(
        ActionRequest("create_note", {"title": "Plain result"}),
        now=NOW,
    )
    lower = result.message.lower()
    assert all(
        term not in lower
        for term in ("tool", "json", "schema", "proposed action", "completed")
    )
    assert result.proposal is None
    database.close()


def test_only_substantial_content_replacement_requires_review() -> None:
    database = Database(":memory:")
    note = database.create_note("Long note", "Original paragraph. " * 80)
    service = ControlActionService(database)
    outcome = service.handle(
        ActionRequest(
            "update_note",
            {
                "note_id": note.id,
                "body": "Completely unrelated replacement. " * 30,
            },
        ),
        now=NOW,
    )

    assert replaces_substantial_content(
        database.get_note(note.id).body,
        "Completely unrelated replacement. " * 30,
    )
    assert outcome.proposal is not None
    assert not outcome.changed
    assert database.get_note(note.id).body == note.body
    database.close()


def test_substantial_replacement_reaches_the_chat_review_boundary() -> None:
    database = Database(":memory:")
    note = database.create_note("Long note", "Original paragraph. " * 80)
    provider = FakeProvider(
        action(
            "update_note",
            note_id=note.id,
            body="Completely unrelated replacement. " * 30,
        )
    )

    result = ControlController(database, provider).run(
        "Replace my Long note with this new content.",
        now=NOW,
        require_action=True,
        allowed_tools=("update_note",),
    )

    assert result.proposal is not None
    assert not result.changed
    assert result.undo is None
    assert database.get_note(note.id).body == note.body
    database.close()
