"""Pure month-grid helpers for the local Calendar view."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Iterable


@dataclass(frozen=True, slots=True)
class MonthCell:
    day: date
    in_month: bool
    has_events: bool
    selected: bool


def month_cells(
    year: int,
    month: int,
    event_dates: Iterable[date] = (),
    *,
    selected: date | None = None,
) -> tuple[MonthCell, ...]:
    """Return a stable six-week Monday-first month grid."""
    first = date(year, month, 1)
    start = first.fromordinal(first.toordinal() - first.weekday())
    event_set = set(event_dates)
    return tuple(
        MonthCell(
            day=day,
            in_month=day.month == month and day.year == year,
            has_events=day in event_set,
            selected=day == selected,
        )
        for offset in range(42)
        for day in (date.fromordinal(start.toordinal() + offset),)
    )


def month_title(day: date) -> str:
    return day.strftime("%B %Y")


WEEKDAY_HEADERS = tuple(calendar.day_abbr[index] for index in range(7))
