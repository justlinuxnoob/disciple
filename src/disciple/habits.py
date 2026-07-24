"""Pure recurrence rules for habits."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date


DAILY = "daily"
WEEKDAYS = "weekdays"
VALID_RECURRENCES = {DAILY, WEEKDAYS}


def normalize_weekdays(values: Iterable[int]) -> tuple[int, ...]:
    """Return unique weekdays in Monday=0 order, rejecting invalid values."""
    weekdays = tuple(sorted(set(values)))
    if any(day < 0 or day > 6 for day in weekdays):
        raise ValueError("Weekdays must be integers from 0 (Monday) to 6 (Sunday).")
    return weekdays


def is_habit_due(
    on_date: date,
    *,
    recurrence: str,
    weekdays: Iterable[int] = (),
    start_date: date | None = None,
    end_date: date | None = None,
) -> bool:
    """Return whether a habit is active and scheduled on ``on_date``."""
    if recurrence not in VALID_RECURRENCES:
        raise ValueError(f"Unknown recurrence: {recurrence}")
    if start_date is not None and on_date < start_date:
        return False
    if end_date is not None and on_date > end_date:
        return False
    if recurrence == DAILY:
        return True
    return on_date.weekday() in normalize_weekdays(weekdays)

