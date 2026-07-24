from __future__ import annotations

from datetime import date

import pytest

from disciple.db import Database
from disciple.habits import is_habit_due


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

