"""Private, session-local references that make short chat follow-ups natural."""

from __future__ import annotations

import json
from dataclasses import dataclass

from disciple.db import Database


_REFERENCE_PREFIX = "disciple-reference:"


@dataclass(frozen=True, slots=True)
class RecentReference:
    """A local record mentioned by the latest successful organizer action."""

    entity: str
    record_id: int
    label: str


def save_references(
    database: Database,
    session_id: int,
    references: tuple[RecentReference, ...],
) -> None:
    """Persist compact hidden references in the existing chat session."""
    if not references:
        return
    payload = [
        {
            "entity": item.entity,
            "record_id": item.record_id,
            "label": item.label,
        }
        for item in references[:14]
    ]
    database.add_chat_message(
        session_id,
        "system",
        _REFERENCE_PREFIX
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
    )


def clear_references(database: Database, session_id: int) -> None:
    """Prevent an undone/deleted record from resolving to an older action."""
    database.add_chat_message(session_id, "system", _REFERENCE_PREFIX + "[]")


def load_references(
    database: Database,
    session_id: int,
    *,
    limit: int = 30,
) -> tuple[RecentReference, ...]:
    """Load the newest valid reference set without exposing it to the model."""
    visible_since_reference = 0
    for message in reversed(
        database.list_chat_messages(session_id, limit=limit)
    ):
        if message.role in {"user", "assistant"}:
            visible_since_reference += 1
            if visible_since_reference > 4:
                return ()
            continue
        if message.role != "system" or not message.content.startswith(
            _REFERENCE_PREFIX
        ):
            continue
        try:
            values = json.loads(message.content[len(_REFERENCE_PREFIX) :])
            references = tuple(
                RecentReference(
                    entity=str(item["entity"]),
                    record_id=int(item["record_id"]),
                    label=str(item["label"]),
                )
                for item in values
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
        if not references:
            return ()
        valid = tuple(
            item for item in references if _still_exists(database, item)
        )
        if valid:
            return valid
    return ()


def load_reference_snapshot(
    database: Database,
    session_id: int,
    *,
    limit: int = 30,
) -> tuple[RecentReference, ...]:
    """Load the latest raw reference set for explicit state verification."""
    visible_since_reference = 0
    for message in reversed(
        database.list_chat_messages(session_id, limit=limit)
    ):
        if message.role in {"user", "assistant"}:
            visible_since_reference += 1
            if visible_since_reference > 4:
                return ()
            continue
        if message.role != "system" or not message.content.startswith(
            _REFERENCE_PREFIX
        ):
            continue
        try:
            values = json.loads(message.content[len(_REFERENCE_PREFIX) :])
            return tuple(
                RecentReference(
                    entity=str(item["entity"]),
                    record_id=int(item["record_id"]),
                    label=str(item["label"]),
                )
                for item in values
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return ()


def _still_exists(database: Database, reference: RecentReference) -> bool:
    getter = {
        "note": database.get_note,
        "habit": database.get_habit,
        "project": database.get_project,
        "event": database.get_event,
    }.get(reference.entity)
    if getter is None:
        return False
    try:
        getter(reference.record_id)
    except KeyError:
        return False
    return True
