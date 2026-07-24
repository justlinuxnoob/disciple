from __future__ import annotations

import sqlite3
from datetime import date
from types import SimpleNamespace

import pytest

from disciple.db import Database
from disciple.habits import is_habit_due
from disciple.views.habits import (
    ACTIVE_HABIT_ACTIONS,
    ARCHIVED_HABIT_ACTIONS,
    HabitsPage,
)


def test_daily_habit_respects_date_bounds() -> None:
    assert is_habit_due(
        date(2026, 7, 24),
        recurrence="daily",
        start_date=date(2026, 7, 24),
        end_date=date(2026, 7, 25),
    )
    assert not is_habit_due(
        date(2026, 7, 23),
        recurrence="daily",
        start_date=date(2026, 7, 24),
    )
    assert not is_habit_due(
        date(2026, 7, 26),
        recurrence="daily",
        end_date=date(2026, 7, 25),
    )


def test_selected_weekdays_use_monday_as_zero() -> None:
    monday = date(2026, 7, 20)
    tuesday = date(2026, 7, 21)
    friday = date(2026, 7, 24)

    assert is_habit_due(monday, recurrence="weekdays", weekdays=(0, 4))
    assert not is_habit_due(tuesday, recurrence="weekdays", weekdays=(0, 4))
    assert is_habit_due(friday, recurrence="weekdays", weekdays=(0, 4))


def test_invalid_recurrence_and_weekday_are_rejected() -> None:
    with pytest.raises(ValueError):
        is_habit_due(date.today(), recurrence="sometimes")
    with pytest.raises(ValueError):
        is_habit_due(date.today(), recurrence="weekdays", weekdays=(7,))


def test_habit_completion_is_local_date_specific_and_idempotent() -> None:
    database = Database(":memory:")
    habit = database.create_habit("Read")
    today = date(2026, 7, 24)
    tomorrow = date(2026, 7, 25)

    assert not database.is_habit_complete(habit.id, today)
    database.set_habit_complete(habit.id, today, True)
    database.set_habit_complete(habit.id, today, True)

    assert database.is_habit_complete(habit.id, today)
    assert not database.is_habit_complete(habit.id, tomorrow)
    assert database.due_habits(today)[0].completed

    database.set_habit_complete(habit.id, today, False)
    assert not database.is_habit_complete(habit.id, today)
    database.close()


def test_archived_habits_are_not_due() -> None:
    database = Database(":memory:")
    habit = database.create_habit("Stretch", non_negotiable=True)
    database.set_habit_archived(habit.id)

    assert database.due_habits(date.today()) == []
    assert database.list_habits() == []
    assert database.list_habits(include_archived=True)[0].archived
    database.close()


def test_habit_actions_keep_permanent_delete_in_archived_view() -> None:
    assert ACTIVE_HABIT_ACTIONS == ("Edit", "Archive")
    assert "Delete permanently" not in ACTIVE_HABIT_ACTIONS
    assert ARCHIVED_HABIT_ACTIONS == ("Restore", "Delete permanently")


def test_permanent_habit_delete_cascades_completion_history() -> None:
    database = Database(":memory:")
    habit = database.create_habit("Temporary deletion check")
    completed_date = date(2026, 7, 25)
    database.set_habit_complete(habit.id, completed_date, True)
    database.set_habit_archived(habit.id)

    database.delete_habit(habit.id)

    assert database.list_habits(include_archived=True) == []
    assert database.connection.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ?",
        (habit.id,),
    ).fetchone()[0] == 0
    database.close()


def test_permanent_delete_reports_success_and_refreshes_immediately() -> None:
    database = Database(":memory:")
    habit = database.create_habit("Temporary deletion check")
    database.set_habit_archived(habit.id)
    messages: list[str] = []
    refreshes: list[bool] = []
    page = SimpleNamespace(
        database=database,
        on_changed=lambda: refreshes.append(True),
        on_message=messages.append,
    )

    HabitsPage._delete(page, habit)

    assert refreshes == [True]
    assert messages == ['Permanently deleted “Temporary deletion check”.']
    assert database.list_habits(include_archived=True) == []
    database.close()


def test_permanent_delete_failure_is_plain_and_does_not_refresh() -> None:
    class FailingDatabase:
        def delete_habit(self, _habit_id: int) -> None:
            raise sqlite3.IntegrityError("technical database detail")

    habit = SimpleNamespace(id=7, name="Reading")
    messages: list[str] = []
    refreshes: list[bool] = []
    page = SimpleNamespace(
        database=FailingDatabase(),
        on_changed=lambda: refreshes.append(True),
        on_message=messages.append,
    )

    HabitsPage._delete(page, habit)

    assert refreshes == []
    assert messages == [
        'Could not permanently delete “Reading”. Please try again.'
    ]


def test_delete_confirmation_names_habit_and_cancel_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(":memory:")
    habit = database.create_habit("Reading")
    database.set_habit_archived(habit.id)
    captured: dict[str, object] = {}

    def capture_confirmation(_parent, **values) -> None:
        captured.update(values)

    monkeypatch.setattr(
        "disciple.views.habits.present_confirmation",
        capture_confirmation,
    )
    page = SimpleNamespace(
        database=database,
        on_changed=lambda: None,
        on_message=lambda _message: None,
    )
    page._delete = lambda selected: HabitsPage._delete(page, selected)

    HabitsPage._confirm_delete(page, habit)

    assert captured["heading"] == 'Permanently delete “Reading”?'
    assert captured["confirm_label"] == "Delete permanently"
    assert captured["destructive"] is True
    assert database.get_habit(habit.id).archived
    database.close()
