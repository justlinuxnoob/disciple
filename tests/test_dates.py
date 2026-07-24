from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.dates import (
    parse_habit_schedule,
    resolve_date_phrase,
    resolve_datetime_phrase,
    resolve_event_range,
)


ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 24, 12, 0, tzinfo=ZONE)


def test_relative_date_phrases_are_resolved_locally() -> None:
    assert resolve_date_phrase("tomorrow", today=NOW.date()) == date(2026, 7, 25)
    assert resolve_date_phrase("next Tuesday", today=NOW.date()) == date(
        2026, 7, 28
    )


def test_relative_datetime_and_duration_are_deterministic() -> None:
    start, end = resolve_event_range(
        "next Tuesday at 2 PM",
        duration_minutes=60,
        all_day=False,
        now=NOW,
        timezone_info=ZONE,
    )

    assert start == datetime(2026, 7, 28, 14, 0, tzinfo=ZONE)
    assert end == datetime(2026, 7, 28, 15, 0, tzinfo=ZONE)


def test_time_only_update_uses_existing_event_date() -> None:
    resolved = resolve_datetime_phrase(
        "3 PM",
        now=NOW,
        timezone_info=ZONE,
        reference_date=date(2026, 7, 28),
    )
    assert resolved == datetime(2026, 7, 28, 15, 0, tzinfo=ZONE)


def test_ambiguous_numeric_date_is_rejected() -> None:
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        resolve_datetime_phrase("08/09 at 2 PM", now=NOW, timezone_info=ZONE)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("daily", ("daily", ())),
        ("weekdays", ("weekdays", (0, 1, 2, 3, 4))),
        ("every Monday, Wednesday, and Friday", ("weekdays", (0, 2, 4))),
    ],
)
def test_weekly_habit_recurrence_parsing(
    text: str, expected: tuple[str, tuple[int, ...]]
) -> None:
    assert parse_habit_schedule(text) == expected

