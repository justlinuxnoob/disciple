"""Small deterministic parsers for supported local dates and schedules."""

from __future__ import annotations

import os
import re
from datetime import date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil import parser as date_parser


WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}


def local_timezone(configured_name: str | None = None) -> tzinfo:
    configured = os.environ.get(
        "DISCIPLE_TIMEZONE", configured_name or ""
    ).strip()
    if configured:
        try:
            return ZoneInfo(configured)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(
                f"DISCIPLE_TIMEZONE is not a known timezone: {configured}"
            ) from exc
    return datetime.now().astimezone().tzinfo or ZoneInfo("UTC")


def resolve_date_phrase(value: str, *, today: date) -> date:
    text = " ".join(value.strip().lower().split())
    if not text:
        raise ValueError("A date is required.")
    if text == "today":
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)
    weekday_match = re.fullmatch(
        r"next\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)",
        text,
    )
    if weekday_match:
        target = WEEKDAYS[weekday_match.group(1)]
        days = (target - today.weekday()) % 7
        return today + timedelta(days=days or 7)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"Invalid date: {value}") from exc
    if re.search(r"\d[/-]\d", text):
        raise ValueError("Use YYYY-MM-DD for numeric dates to avoid ambiguity.")
    try:
        parsed = date_parser.parse(
            value,
            fuzzy=False,
            default=datetime.combine(today, time.min),
        )
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Could not resolve date: {value}") from exc
    return parsed.date()


def resolve_datetime_phrase(
    value: str,
    *,
    now: datetime,
    timezone_info: tzinfo | None = None,
    reference_date: date | None = None,
) -> datetime:
    zone = timezone_info or local_timezone()
    local_now = now.astimezone(zone) if now.tzinfo else now.replace(tzinfo=zone)
    text = " ".join(value.strip().lower().split())
    if not text:
        raise ValueError("A date and time are required.")

    relative = re.fullmatch(
        r"(today|tomorrow|next\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))"
        r"(?:\s+at\s+(.+))?",
        text,
    )
    if relative:
        day = resolve_date_phrase(relative.group(1), today=local_now.date())
        time_text = relative.group(2)
        if not time_text:
            raise ValueError("Include a time, for example 'tomorrow at 6 PM'.")
        return datetime.combine(day, _parse_time(time_text), zone)

    time_only = re.fullmatch(r"(?:at\s+)?(.+)", text)
    if reference_date is not None and time_only and _contains_time(text):
        return datetime.combine(
            reference_date,
            _parse_time(time_only.group(1)),
            zone,
        )

    if re.search(r"\d[/-]\d", text) and not re.search(
        r"\d{4}-\d{2}-\d{2}", text
    ):
        raise ValueError("Use YYYY-MM-DD for numeric dates to avoid ambiguity.")
    if not _contains_time(text):
        raise ValueError("Include an explicit time, such as 'at 2 PM'.")
    try:
        parsed = date_parser.parse(
            value,
            fuzzy=False,
            default=local_now.replace(hour=0, minute=0, second=0, microsecond=0),
        )
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Could not resolve date and time: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    return parsed.astimezone(zone).replace(second=0, microsecond=0)


def resolve_event_range(
    when: str,
    *,
    duration_minutes: int,
    all_day: bool,
    now: datetime,
    timezone_info: tzinfo | None = None,
    reference_date: date | None = None,
) -> tuple[datetime, datetime]:
    if duration_minutes <= 0 or duration_minutes > 10080:
        raise ValueError("Duration must be between 1 minute and 7 days.")
    zone = timezone_info or local_timezone()
    if all_day:
        day = resolve_date_phrase(when, today=now.astimezone(zone).date())
        start = datetime.combine(day, time.min, zone)
        duration_days = max(1, (duration_minutes + 1439) // 1440)
        return start, start + timedelta(days=duration_days)
    start = resolve_datetime_phrase(
        when,
        now=now,
        timezone_info=zone,
        reference_date=reference_date,
    )
    return start, start + timedelta(minutes=duration_minutes)


def parse_habit_schedule(value: str) -> tuple[str, tuple[int, ...]]:
    text = " ".join(value.strip().lower().replace(",", " ").split())
    if text in {"daily", "every day"}:
        return "daily", ()
    if text in {"weekdays", "every weekday"}:
        return "weekdays", (0, 1, 2, 3, 4)
    text = re.sub(r"^every\s+", "", text)
    words = [word for word in re.split(r"\s+(?:and\s+)?", text) if word]
    days: set[int] = set()
    for word in words:
        clean = word.strip()
        if clean == "and":
            continue
        if clean not in WEEKDAYS:
            raise ValueError(
                "Schedule must be daily, weekdays, or named weekdays."
            )
        days.add(WEEKDAYS[clean])
    if not days:
        raise ValueError("Select at least one weekday.")
    return "weekdays", tuple(sorted(days))


def _contains_time(value: str) -> bool:
    return bool(
        re.search(r"\b\d{1,2}:\d{2}\b", value)
        or re.search(r"\b\d{1,2}\s*(?:am|pm)\b", value)
        or re.search(r"t\d{2}:\d{2}", value)
    )


def _parse_time(value: str) -> time:
    if not _contains_time(value):
        raise ValueError("Include an explicit time, such as '6 PM'.")
    try:
        parsed = date_parser.parse(value, fuzzy=False)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Could not resolve time: {value}") from exc
    return parsed.time().replace(second=0, microsecond=0, tzinfo=None)
