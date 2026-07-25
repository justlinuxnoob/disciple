"""Compact, read-only organizer snapshot for grounded daily conversation."""

from __future__ import annotations

from datetime import datetime

from disciple.db import Database


def build_daily_snapshot(database: Database, now: datetime) -> str:
    """Return bounded current application data without exposing full databases."""
    today = now.date()
    habits = database.due_habits(today)[:8]
    due_ids = {item.habit.id for item in habits}
    other_habits = [
        habit
        for habit in database.list_habits()
        if habit.id not in due_ids
    ][:6]
    events = database.events_for_date(today, now.tzinfo)[:8]
    projects = database.list_projects()[:6]
    notes = database.list_notes(normal_only=True)[:4]

    lines = [f"[Disciple today: {today.isoformat()}]"]
    lines.append(
        "Habits: "
        + (
            "; ".join(
                item.habit.name + (" (done)" if item.completed else " (due)")
                for item in habits
            )
            if habits
            else "none due"
        )
    )
    if other_habits:
        lines.append(
            "Other active habits: "
            + "; ".join(
                f"{habit.name} ({habit.recurrence})"
                for habit in other_habits
            )
        )
    lines.append(
        "Calendar: "
        + (
            "; ".join(
                f"{event.title} at {event.start_datetime.strftime('%H:%M')}"
                for event in events
            )
            if events
            else "nothing scheduled"
        )
    )
    lines.append(
        "Active projects: "
        + (
            "; ".join(project.name for project in projects)
            if projects
            else "none"
        )
    )
    lines.append(
        "Recent note titles: "
        + (
            "; ".join(note.title for note in notes)
            if notes
            else "none"
        )
    )
    lines.append(
        "Use only this saved data and the personal context when useful. "
        "Do not imply that any other records exist, and do not change data."
    )
    return "\n".join(lines)
