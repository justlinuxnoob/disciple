"""Deterministic routing between conversation and Disciple actions."""

from __future__ import annotations

import re
from dataclasses import dataclass


CHAT = "chat"
ACTION = "action"
AMBIGUOUS = "ambiguous"
AMBIGUOUS_REPLY = "Do you want me to change Disciple or just discuss this?"

_ENTITIES = (
    "note", "notes", "habit", "habits", "project", "projects",
    "calendar", "event", "events", "appointment", "appointments",
    "gym",
)
_ACTION_VERBS = (
    "add", "create", "save", "remember", "update", "edit", "change",
    "move", "schedule", "mark", "complete", "list", "show", "search",
    "find",
)
_DISCUSSION_PREFIXES = (
    "what is", "what are some", "how does", "how do", "why ",
    "explain ", "should i", "help me think", "give me advice",
)
_AMBIGUOUS_VERBS = ("organize", "plan", "review", "work on", "help with")


@dataclass(frozen=True, slots=True)
class RoutedMessage:
    route: str
    message: str
    allowed_tools: tuple[str, ...] = ()


def route_message(value: str) -> RoutedMessage:
    message = value.strip()
    override = re.match(r"^/(do|ask)(?:\s+|$)", message, flags=re.IGNORECASE)
    if override:
        cleaned = message[override.end() :].strip()
        return RoutedMessage(
            ACTION if override.group(1).lower() == "do" else CHAT,
            cleaned,
        )

    text = " ".join(message.lower().split())
    if not text:
        return RoutedMessage(CHAT, "")
    if text.startswith(_DISCUSSION_PREFIXES):
        return RoutedMessage(CHAT, message)
    if text.startswith("remember that ") or text.startswith("keep in mind that "):
        return RoutedMessage(ACTION, message, ("save_context_note",))

    has_entity = bool(
        re.search(rf"\b(?:{'|'.join(_ENTITIES)})\b", text)
    )
    has_action_verb = bool(
        re.search(rf"\b(?:{'|'.join(_ACTION_VERBS)})\b", text)
    )
    read_today = bool(
        re.search(
            r"\bwhat\b.*\b(?:have|habits|events|calendar)\b.*\btoday\b",
            text,
        )
    )
    read_collection = bool(
        re.search(
            r"\b(?:what|which)\b.*\b(?:notes|habits|projects|events|appointments)\b"
            r".*\b(?:have|saved|today|upcoming)\b",
            text,
        )
        or re.search(
            r"\bdo i have\b.*\b(?:notes|habits|projects|events|appointments)\b",
            text,
        )
    )
    if read_today:
        return RoutedMessage(ACTION, message, ("get_today",))
    if has_entity and has_action_verb:
        if re.search(r"\b(?:remember|keep in mind)\b", text):
            return RoutedMessage(ACTION, message, ("save_context_note",))
        if re.search(r"\b(?:note|notes)\b", text):
            if re.search(r"\b(?:search|find|list|show)\b", text):
                return RoutedMessage(ACTION, message, ("search_notes",))
            if re.search(r"\b(?:update|edit|change)\b", text):
                return RoutedMessage(ACTION, message, ("update_note",))
            return RoutedMessage(ACTION, message, ("create_note",))
        if re.search(r"\b(?:habit|habits|gym)\b", text):
            if re.search(r"\b(?:complete|mark)\b", text):
                return RoutedMessage(ACTION, message, ("complete_habit",))
            if read_collection or re.search(r"\b(?:list|show)\b", text):
                return RoutedMessage(ACTION, message, ("list_habits", "get_today"))
            return RoutedMessage(ACTION, message, ("create_habit",))
        if re.search(r"\b(?:project|projects)\b", text):
            if read_collection or re.search(r"\b(?:list|show)\b", text):
                return RoutedMessage(ACTION, message, ("list_projects",))
            if re.search(r"\b(?:update|edit|change)\b", text):
                return RoutedMessage(ACTION, message, ("update_project",))
            return RoutedMessage(ACTION, message, ("create_project", "create_note"))
        if re.search(
            r"\b(?:calendar|event|events|appointment|appointments)\b", text
        ):
            if re.search(r"\b(?:move|update|edit|change)\b", text):
                return RoutedMessage(ACTION, message, ("update_event",))
            if read_collection or re.search(r"\b(?:list|show)\b", text):
                return RoutedMessage(ACTION, message, ("list_events", "get_today"))
            return RoutedMessage(ACTION, message, ("create_event",))
    if read_collection:
        if re.search(r"\bhabits\b", text):
            return RoutedMessage(ACTION, message, ("list_habits",))
        if re.search(r"\bprojects\b", text):
            return RoutedMessage(ACTION, message, ("list_projects",))
        if re.search(r"\b(?:events|appointments)\b", text):
            return RoutedMessage(ACTION, message, ("list_events",))
    if has_entity and any(
        re.search(rf"\b{re.escape(verb)}\b", text)
        for verb in _AMBIGUOUS_VERBS
    ):
        return RoutedMessage(AMBIGUOUS, message)
    return RoutedMessage(CHAT, message)
