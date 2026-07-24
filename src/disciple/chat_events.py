"""Small persisted UI events that share a normal chat session."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from disciple.control import PendingAction


PREFIX = "disciple-event:"


def encode_activity(label: str, *, technical_details: str = "") -> str:
    return PREFIX + json.dumps(
        {
            "type": "activity",
            "label": label,
            "technical_details": technical_details,
        },
        separators=(",", ":"),
    )


def encode_proposal(
    pending: PendingAction, *, status: str = "pending", result: str = ""
) -> str:
    return PREFIX + json.dumps(
        {
            "type": "proposal",
            "status": status,
            "tool": pending.tool,
            "arguments": _encode_value(pending.arguments),
            "changes": list(pending.changes),
            "result": result,
        },
        separators=(",", ":"),
    )


def decode_event(content: str) -> dict[str, Any] | None:
    if not content.startswith(PREFIX):
        return None
    try:
        value = json.loads(content[len(PREFIX) :])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def pending_from_event(event: dict[str, Any]) -> PendingAction:
    return PendingAction(
        tool=str(event["tool"]),
        arguments=_decode_value(event["arguments"]),
        changes=tuple(str(change) for change in event["changes"]),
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
        return {key: _encode_value(item) for key, item in value.items()}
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
