"""Persisted, session-scoped pending organizer intent.

Pending state is stored as private system messages so it survives a short UI
restart without changing Disciple's database schema. It is never sent to a
model or rendered as conversation text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from disciple.db import Database


PREFIX = "disciple-pending:"
DEFAULT_TTL = timedelta(minutes=30)
PENDING_INTENT_TYPES = frozenset(
    {
        "yes_no_confirmation",
        "remember_preference",
        "create_project",
        "ambiguous_record_selection",
        "missing_event_time",
        "missing_argument",
        "am_pm_clarification",
        "schedule_distribution",
        "destructive_confirmation",
        "retry_action",
        # An action Disciple proposed itself in conversation, kept with
        # validated arguments so plain acceptance can execute it locally.
        "proposed_action",
    }
)


@dataclass(frozen=True, slots=True)
class PendingState:
    intent_type: str
    arguments: dict[str, Any]
    missing_field: str
    requested_decision: str
    referenced_record_ids: dict[str, tuple[int, ...]]
    created_at: datetime
    expires_at: datetime
    session_id: int
    # Set for a proposed action: the fields still needed before it can run,
    # and the assistant message that made the proposal.
    missing_fields: tuple[str, ...] = ()
    source_message: str = ""
    domain: str = ""
    intended_action: str = ""
    originating_assistant_message_id: int | None = None

    def __post_init__(self) -> None:
        if self.intent_type not in PENDING_INTENT_TYPES:
            raise ValueError(f"Unsupported pending intent: {self.intent_type}")
        if self.created_at.tzinfo is None or self.expires_at.tzinfo is None:
            raise ValueError("Pending timestamps must include a timezone.")
        if self.expires_at <= self.created_at:
            raise ValueError("Pending expiry must be after its creation.")
        if self.session_id <= 0:
            raise ValueError("Pending state requires an originating session.")
        if (
            self.originating_assistant_message_id is not None
            and self.originating_assistant_message_id <= 0
        ):
            raise ValueError("Originating assistant message ID must be positive.")


def new_pending(
    intent_type: str,
    arguments: dict[str, Any],
    *,
    missing_field: str,
    requested_decision: str,
    session_id: int,
    now: datetime,
    referenced_record_ids: dict[str, tuple[int, ...]] | None = None,
    ttl: timedelta = DEFAULT_TTL,
    missing_fields: tuple[str, ...] = (),
    source_message: str = "",
    domain: str = "",
    intended_action: str = "",
    originating_assistant_message_id: int | None = None,
) -> PendingState:
    current = _aware(now)
    resolved_action = (
        intended_action
        or str(arguments.get("tool", ""))
        or _action_for_intent(intent_type)
    )
    return PendingState(
        intent_type=intent_type,
        arguments=dict(arguments),
        missing_field=missing_field,
        requested_decision=requested_decision,
        referenced_record_ids=dict(referenced_record_ids or {}),
        created_at=current,
        expires_at=current + ttl,
        session_id=session_id,
        missing_fields=tuple(missing_fields),
        source_message=source_message,
        domain=domain or _domain_for_action(resolved_action),
        intended_action=resolved_action,
        originating_assistant_message_id=originating_assistant_message_id,
    )


def save_pending(database: Database, state: PendingState) -> PendingState:
    database.get_chat_session(state.session_id)
    database.add_chat_message(
        state.session_id,
        "system",
        PREFIX
        + json.dumps(
            {
                "operation": "set",
                "state": _encode_state(state),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )
    return state


def clear_pending(
    database: Database,
    session_id: int,
    *,
    reason: str = "cleared",
) -> None:
    database.add_chat_message(
        session_id,
        "system",
        PREFIX
        + json.dumps(
            {"operation": "clear", "reason": reason},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )


def load_pending(
    database: Database,
    session_id: int,
    *,
    now: datetime | None = None,
) -> PendingState | None:
    current = _aware(now or datetime.now(timezone.utc))
    for message in reversed(database.list_chat_messages(session_id)):
        if message.role != "system" or not message.content.startswith(PREFIX):
            continue
        event = _decode_event(message.content)
        if event is None:
            continue
        if event.get("operation") == "clear":
            return None
        if event.get("operation") != "set":
            continue
        try:
            state = _decode_state(event["state"])
        except (KeyError, TypeError, ValueError):
            return None
        if state.session_id != session_id:
            return None
        if current >= state.expires_at.astimezone(current.tzinfo):
            clear_pending(database, session_id, reason="expired")
            return None
        return state
    return None


def _decode_event(content: str) -> dict[str, Any] | None:
    try:
        value = json.loads(content[len(PREFIX) :])
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _encode_state(state: PendingState) -> dict[str, Any]:
    return {
        "intent_type": state.intent_type,
        "arguments": _encode_value(state.arguments),
        "missing_field": state.missing_field,
        "requested_decision": state.requested_decision,
        "referenced_record_ids": {
            key: list(values)
            for key, values in state.referenced_record_ids.items()
        },
        "created_at": state.created_at.isoformat(),
        "expires_at": state.expires_at.isoformat(),
        "session_id": state.session_id,
        "missing_fields": list(state.missing_fields),
        "source_message": state.source_message,
        "domain": state.domain,
        "intended_action": state.intended_action,
        "originating_assistant_message_id": (
            state.originating_assistant_message_id
        ),
    }


def _decode_state(value: dict[str, Any]) -> PendingState:
    record_ids = value.get("referenced_record_ids", {})
    if not isinstance(record_ids, dict):
        raise TypeError("Pending record IDs must be an object.")
    return PendingState(
        intent_type=str(value["intent_type"]),
        arguments=_decode_value(value["arguments"]),
        missing_field=str(value["missing_field"]),
        requested_decision=str(value["requested_decision"]),
        referenced_record_ids={
            str(key): tuple(int(item) for item in items)
            for key, items in record_ids.items()
        },
        created_at=datetime.fromisoformat(value["created_at"]),
        expires_at=datetime.fromisoformat(value["expires_at"]),
        session_id=int(value["session_id"]),
        missing_fields=tuple(
            str(item) for item in value.get("missing_fields", ())
        ),
        source_message=str(value.get("source_message", "")),
        domain=str(value.get("domain", "")),
        intended_action=str(value.get("intended_action", "")),
        originating_assistant_message_id=(
            int(value["originating_assistant_message_id"])
            if value.get("originating_assistant_message_id") is not None
            else None
        ),
    )


def _encode_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"$type": "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {"$type": "date", "value": value.isoformat()}
    if isinstance(value, tuple):
        return {"$type": "tuple", "value": [_encode_value(item) for item in value]}
    if isinstance(value, list):
        return [_encode_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _encode_value(item) for key, item in value.items()}
    return value


def _decode_value(value: Any) -> Any:
    if isinstance(value, dict) and value.get("$type") == "datetime":
        return datetime.fromisoformat(value["value"])
    if isinstance(value, dict) and value.get("$type") == "date":
        return date.fromisoformat(value["value"])
    if isinstance(value, dict) and value.get("$type") == "tuple":
        return tuple(_decode_value(item) for item in value["value"])
    if isinstance(value, dict):
        return {key: _decode_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_value(item) for item in value]
    return value


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _domain_for_action(action_name: str) -> str:
    if "context" in action_name:
        return "memory"
    if "note" in action_name:
        return "notes"
    if "habit" in action_name:
        return "habits"
    if "project" in action_name:
        return "projects"
    if "event" in action_name or "schedule" in action_name:
        return "calendar"
    return ""


def _action_for_intent(intent_type: str) -> str:
    return {
        "remember_preference": "save_context_note",
        "create_project": "create_project",
        "schedule_distribution": "schedule_work",
    }.get(intent_type, "")
