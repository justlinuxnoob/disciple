"""Deterministic routing between conversation and Disciple actions."""

from __future__ import annotations

import re
from dataclasses import dataclass


CHAT = "chat"
GROUNDED_CHAT = "grounded_chat"
ACTION = "action"
AMBIGUOUS = "ambiguous"
UNDO = "undo"
PENDING_CONTINUATION = "pending_continuation"
CLARIFICATION = AMBIGUOUS
DESTRUCTIVE_CONFIRMATION = "destructive_confirmation"
NORMAL_CONVERSATION = "normal_conversation"
READ_ONLY_ORGANIZER = "read_only_organizer"
ORGANIZER_WRITE = "organizer_write"
AMBIGUOUS_REPLY = "Do you want me to change Disciple or just discuss this?"

_ENTITIES = (
    "note", "notes", "habit", "habits", "project", "projects",
    "calendar", "event", "events", "appointment", "appointments",
    "gym", "context", "conversation", "chat",
)
_ACTION_VERBS = (
    "add", "create", "save", "remember", "update", "edit", "change",
    "move", "schedule", "mark", "complete", "list", "show", "search", "make",
    "find", "archive", "restore", "stop", "bring", "turn", "link", "attach",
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
    clarification: str = ""

    @property
    def mode(self) -> str:
        if self.route == UNDO:
            return UNDO
        if self.route == AMBIGUOUS:
            return CLARIFICATION
        if self.route == GROUNDED_CHAT:
            return READ_ONLY_ORGANIZER
        if self.route == ACTION:
            read_tools = {
                "get_today",
                "search_notes",
                "list_habits",
                "list_projects",
                "list_events",
            }
            if self.allowed_tools and set(self.allowed_tools) <= read_tools:
                return READ_ONLY_ORGANIZER
            return ORGANIZER_WRITE
        return NORMAL_CONVERSATION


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
    if re.fullmatch(
        r"(?:actually\s+)?(?:please\s+)?undo"
        r"(?:\s+(?:that|it|the last change|that completion))?[.!]?",
        text,
    ):
        return RoutedMessage(UNDO, message)
    if re.search(
        r"\b(?:schedule|plan|work)\b.*\b\d{1,3}(?:\.\d+)?\s*hours?\b"
        r".*\bnext week\b",
        text,
    ) or re.search(
        r"\b\d{1,3}(?:\.\d+)?\s*hours?\b.*\b(?:work|schedule)\b"
        r".*\bnext week\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("schedule_work",))
    if re.search(
        r"\b(?:can|could|will|would)\s+you\s+remember\s+that\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("save_context_note",))
    if re.search(
        r"\b(?:i(?:'m| am)\s+starting|i(?:'m| am)\s+creating|start)\s+"
        r"(?:a\s+)?project\s+(?:called|named)\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("create_project",))
    if re.fullmatch(
        r"(?:this\s+)?(?:monday|tuesday|wednesday|thursday|friday|"
        r"saturday|sunday)\s+i\s+have\s+(?:a|an)\s+.+\s+at\s+"
        r"\d{1,2}(?::\d{2})?\s*(?:am|pm)[.!]?",
        text,
    ):
        return RoutedMessage(ACTION, message, ("create_event",))
    if re.search(
        r"\bcreate\s+(?:a\s+)?project\s+(?:called|named)\b.*\band\b.*"
        r"\b(?:link|attach|add)\b.*\b(?:note|to it|under it)\b",
        text,
    ):
        return RoutedMessage(
            ACTION, message, ("create_project", "update_note")
        )
    if re.search(
        r"\b(?:save|summarize|turn)\b.*\b(?:conversation|chat|what we decided)\b",
        text,
    ) or re.search(
        r"\bsave\s+(?:this|that|those|the)\b.*\b(?:as|to)\b.*\bnote",
        text,
    ) or re.search(
        r"\b(?:save|add|turn)\b.*\b(?:this|that|those|ideas?|routine|summary)\b"
        r".*\b(?:project\s+)?notes?\b",
        text,
    ) or re.search(
        r"\bsave\s+(?:this|that)\b.*\b(?:to|under)\s+(?:my\s+)?"
        r"[a-z0-9][\w -]*\s+project\b",
        text,
    ) or re.search(
        r"\bsave\s+that\s+(?:thing|stuff)\b.*\b(?:to|under)\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("create_conversation_note",))
    if (
        text.startswith("remember that ")
        or text.startswith("please remember that ")
        or text.startswith("keep in mind that ")
        or text.startswith("for future advice")
        or re.search(r"\bsave\b.*\bas context\b", text)
        or re.search(r"\bremember\b.*\bpreferences?\b", text)
    ):
        return RoutedMessage(ACTION, message, ("save_context_note",))
    if re.search(
        r"\bwhat\b.*\b(?:calendar|events?|appointments?)\b.*"
        r"\b(?:tomorrow|next\s+\w+|\d{4}-\d{2}-\d{2})\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("list_events",))
    if (
        re.search(r"\b(?:add|create|schedule)\b", text)
        and re.search(
            r"\b(?:today|tomorrow|next\s+"
            r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
            r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
            r"\d{4}-\d{2}-\d{2})\b",
            text,
        )
        and re.search(r"\b(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", text)
        and not re.search(r"\b(?:habit|daily|weekdays?|every)\b", text)
    ):
        return RoutedMessage(ACTION, message, ("create_event",))
    if re.search(r"\bstop showing\b.+", text):
        return RoutedMessage(
            ACTION, message, ("archive_habit", "archive_project")
        )
    if re.search(r"\bbring\b.+\bback\b", text):
        return RoutedMessage(
            ACTION, message, ("restore_habit", "restore_project")
        )
    if re.search(r"\bmark\b.+\b(?:done|complete)\b", text):
        return RoutedMessage(ACTION, message, ("complete_habit",))
    if re.fullmatch(
        r"(?:please\s+)?make\s+(?:it|that)\s+(?:non[- ]negotiable|"
        r"(?:only\s+)?weekdays)(?:\s+actually)?[.!]?",
        text,
    ):
        return RoutedMessage(ACTION, message, ("update_habit",))
    if re.fullmatch(
        r"(?:wait[, ]+\s*)?(?:please\s+)?make\s+(?:it|that)\s+"
        r"\d{1,2}(?::\d{2})?\s*(?:am|pm)?[.!]?",
        text,
    ):
        return RoutedMessage(ACTION, message, ("update_event",))
    if re.fullmatch(
        r"(?:please\s+)?move\s+(?:it|that)\s+(?:to\s+)?"
        r"\d{1,2}(?::\d{2})?\s*(?:am|pm)?[.!]?",
        text,
    ):
        return RoutedMessage(ACTION, message, ("update_event",))
    if re.fullmatch(
        r"(?:please\s+)?rename\s+(?:it|that)\s+(?:to\s+)?.+",
        text,
    ):
        return RoutedMessage(
            ACTION,
            message,
            ("update_note", "update_habit", "update_project", "update_event"),
        )
    if re.fullmatch(
        r"(?:please\s+)?(?:link|attach|add)\s+.+\s+"
        r"(?:to|under)\s+(?:it|that|the project)[.!]?",
        text,
    ):
        return RoutedMessage(ACTION, message, ("update_note",))
    if re.search(
        r"\bwhat should i focus on\b.*\b(?:today|calendar|habits?|projects?|notes?)\b",
        text,
    ):
        return RoutedMessage(GROUNDED_CHAT, message)
    if re.search(
        r"\b(?:show|list)\b.*\b(?:today|today's)\b.*\b(?:organizer|items?)\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("get_today",))
    if re.fullmatch(
        r"(?:please\s+)?(?:add|make|create)\s+.+\s+"
        r"(?:every\s*day|everyday|daily|weekdays?|every\s+"
        r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))"
        r"(?:\s+.*)?[.!]?",
        text,
    ):
        return RoutedMessage(ACTION, message, ("create_habit",))
    shorthand_event = re.fullmatch(
        r"(?:please\s+)?(?:put|schedule|add)\s+.+\s+"
        r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s+"
        r"(?:at\s+)?"
        r"\d{1,2}(?::\d{2})?[.!]?",
        text,
    )
    if shorthand_event:
        return RoutedMessage(
            AMBIGUOUS,
            message,
            clarification="What time did you mean—AM or PM?",
        )
    if re.search(
        r"\b(?:delete|remove|permanently remove)\b.*"
        r"\b(?:calendar|event|appointment|dentist)\b",
        text,
    ):
        return RoutedMessage(ACTION, message, ("delete_event",))
    if re.fullmatch(
        r"(?:please\s+)?delete\s+(?:the\s+)?(?:old\s+one|it|that)[.!]?",
        text,
    ):
        return RoutedMessage(
            AMBIGUOUS,
            message,
            clarification="Which item do you want to delete?",
        )
    if text.startswith(_DISCUSSION_PREFIXES):
        return RoutedMessage(CHAT, message)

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
            if re.search(r"\b(?:archive|stop showing|stop)\b", text):
                return RoutedMessage(ACTION, message, ("archive_habit",))
            if re.search(r"\b(?:restore|bring)\b", text):
                return RoutedMessage(ACTION, message, ("restore_habit",))
            if re.search(r"\b(?:update|edit|change)\b", text):
                return RoutedMessage(ACTION, message, ("update_habit",))
            if re.search(r"\b(?:complete|mark)\b", text):
                return RoutedMessage(ACTION, message, ("complete_habit",))
            if read_collection or re.search(r"\b(?:list|show)\b", text):
                return RoutedMessage(ACTION, message, ("list_habits", "get_today"))
            return RoutedMessage(ACTION, message, ("create_habit",))
        if re.search(r"\b(?:project|projects)\b", text):
            if re.search(r"\b(?:archive|stop showing|stop)\b", text):
                return RoutedMessage(ACTION, message, ("archive_project",))
            if re.search(r"\b(?:restore|bring)\b", text):
                return RoutedMessage(ACTION, message, ("restore_project",))
            if read_collection or re.search(r"\b(?:list|show)\b", text):
                return RoutedMessage(ACTION, message, ("list_projects",))
            if re.search(r"\b(?:update|edit|change)\b", text):
                return RoutedMessage(ACTION, message, ("update_project",))
            return RoutedMessage(ACTION, message, ("create_project", "create_note"))
        if re.search(
            r"\b(?:calendar|event|events|appointment|appointments)\b", text
        ):
            if re.search(r"\b(?:move|update|edit|change)\b", text) or (
                re.search(r"\b(?:make|set)\b", text)
                and re.search(
                    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)?\b", text
                )
            ):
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
