from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.db import Database


ZONE = ZoneInfo("Europe/Vilnius")


def test_calendar_crud_and_today_query() -> None:
    database = Database(":memory:")
    project = database.create_project("Health")
    event = database.create_event(
        "Dentist",
        datetime(2026, 7, 28, 14, 0, tzinfo=ZONE),
        datetime(2026, 7, 28, 15, 0, tzinfo=ZONE),
        description="Routine visit",
        project_id=project.id,
    )

    assert database.events_for_date(date(2026, 7, 28), ZONE)[0].id == event.id
    assert database.get_event(event.id).project_name == "Health"

    moved = database.update_event(
        event.id,
        event.title,
        datetime(2026, 7, 28, 15, 0, tzinfo=ZONE),
        datetime(2026, 7, 28, 16, 0, tzinfo=ZONE),
        description=event.description,
        project_id=project.id,
    )
    assert moved.start_datetime.hour == 15

    database.delete_event(event.id)
    assert database.list_events() == []
    database.close()


def test_calendar_rejects_naive_or_reversed_ranges() -> None:
    database = Database(":memory:")
    with pytest.raises(ValueError, match="timezone"):
        database.create_event(
            "Naive",
            datetime(2026, 7, 28, 14),
            datetime(2026, 7, 28, 15),
        )
    with pytest.raises(ValueError, match="after"):
        database.create_event(
            "Backwards",
            datetime(2026, 7, 28, 15, tzinfo=ZONE),
            datetime(2026, 7, 28, 14, tzinfo=ZONE),
        )
    database.close()

