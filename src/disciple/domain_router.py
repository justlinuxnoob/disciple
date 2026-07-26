"""Deterministic domain routing and bounded action retrieval."""

from __future__ import annotations

import re
from dataclasses import dataclass

from disciple.language import normalize_human_text
from disciple.proposals import durable_preference
from disciple.references import RecentReference


DOMAINS = frozenset(
    {
        "conversation",
        "today",
        "notes",
        "memory",
        "habits",
        "projects",
        "calendar",
        "destructive",
        "pending",
        "undo",
    }
)
_WRITE_WORDS = re.compile(
    r"\b(?:add|create|save|remember|make|start|starting|schedule|move|"
    r"change|update|edit|mark|archive|restore|delete|remove|link|attach)\b"
)
_READ_WORDS = re.compile(r"\b(?:what|which|show|list|find|search|do i have)\b")


@dataclass(frozen=True, slots=True)
class DomainRoute:
    selected_domain: str
    confidence: float
    relevant_local_context: tuple[RecentReference, ...]
    candidate_actions: tuple[str, ...]
    model_request_necessary: bool
    clarification: str = ""

    def __post_init__(self) -> None:
        if self.selected_domain not in DOMAINS:
            raise ValueError(f"Unsupported domain: {self.selected_domain}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("Route confidence must be between 0 and 1.")
        if len(self.candidate_actions) > 4:
            raise ValueError("A domain route may expose at most four actions.")


def route_domain(
    message: str,
    *,
    references: tuple[RecentReference, ...] = (),
    has_pending: bool = False,
) -> DomainRoute:
    """Route one normalized message without consulting a model."""
    text = normalize_human_text(message)
    context = tuple(references[:4])
    if has_pending:
        return DomainRoute("pending", 1.0, context, (), False)
    if re.fullmatch(
        r"(?:actually\s+)?undo(?:\s+(?:that|it|the last change))?[.!]?",
        text,
    ):
        return DomainRoute("undo", 1.0, context, (), False)

    if _memory_intent(text):
        return DomainRoute("memory", 0.99, context, (), False)
    if _today_intent(text):
        return DomainRoute("today", 0.98, context, ("get_today",), False)
    if _discussion_intent(text):
        return DomainRoute("conversation", 0.98, context, (), True)
    if _destructive_intent(text):
        actions = ("delete_event", "request_clarification")
        return DomainRoute("destructive", 0.98, context, actions, True)
    if _calendar_intent(text):
        return _calendar_route(text, context)
    if _habit_intent(text):
        return _habit_route(text, context)
    if _project_intent(text):
        return _project_route(text, context)
    if _note_intent(text):
        return _note_route(text, context)

    # Statement-form recurrence is a habit even without the noun "habit".
    if re.search(r"\bi need to\b.+\b(?:every day|daily|every weekday)\b", text):
        return DomainRoute(
            "habits",
            0.9,
            context,
            ("create_habit", "request_clarification"),
            True,
        )
    # Hours attached to a known project/time range belong to Calendar.
    if re.search(r"\b\d+(?:\.\d+)?\s*hours?\b", text) and re.search(
        r"\b(?:next week|calendar|schedule|work)\b", text
    ):
        return DomainRoute(
            "calendar",
            0.92,
            context,
            ("create_event", "request_clarification"),
            True,
        )
    return DomainRoute("conversation", 0.86, context, (), True)


def _memory_intent(text: str) -> bool:
    if re.search(
        r"\b(?:can|could|do|does)\s+disciple\s+remember\b", text
    ):
        return False
    if re.search(r"\b(?:remember|keep in mind|save as context)\b", text):
        return True
    return durable_preference(text) is not None


def _today_intent(text: str) -> bool:
    return bool(
        re.search(r"\b(?:today|today's)\b", text)
        and re.search(r"\b(?:what|show|list|focus|due|calendar|habits?)\b", text)
    )


def _discussion_intent(text: str) -> bool:
    """Keep capability questions and domain discussion out of write mode."""
    return bool(
        re.match(
            r"(?:explain|discuss|talk (?:about|through)|think with me|help me (?:think|"
            r"consider)|why\b|how\b|what (?:is|makes|are some)\b|"
            r"can disciple\b)",
            text,
        )
        and not re.search(
            r"\b(?:add|create|save|remember|schedule|move|update|edit|"
            r"archive|delete|remove|mark)\b.+\b(?:for me|to my)\b",
            text,
        )
    )


def _destructive_intent(text: str) -> bool:
    return bool(
        re.search(r"\b(?:delete|remove|permanently remove)\b", text)
        and re.search(r"\b(?:event|appointment|calendar|it|that)\b", text)
    )


def _calendar_intent(text: str) -> bool:
    return bool(
        re.search(r"\b(?:calendar|event|appointment|meeting|dentist)\b", text)
        or re.search(
            r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|"
            r"sunday|tomorrow|next week)\b.*\b(?:at\s+)?\d{1,2}"
            r"(?::\d{2})?\s*(?:am|pm)?\b",
            text,
        )
        or re.search(r"\b(?:move|schedule)\s+it\s+(?:to|at)\b", text)
    )


def _habit_intent(text: str) -> bool:
    return bool(
        re.search(r"\b(?:habit|routine)\b", text)
        or re.search(
            r"\b(?:exercise|work out|read|meditate|stretch)\b.*"
            r"\b(?:daily|every day|every weekday|weekdays)\b",
            text,
        )
    )


def _project_intent(text: str) -> bool:
    return bool(re.search(r"\bprojects?\b", text))


def _note_intent(text: str) -> bool:
    return bool(
        re.search(r"\bnotes?\b", text)
        or re.search(
            r"\b(?:save|summarize|turn) "
            r"(?:this|that|the conversation|our chat|what we decided)\b",
            text,
        )
    )


def _calendar_route(
    text: str, context: tuple[RecentReference, ...]
) -> DomainRoute:
    if _READ_WORDS.search(text) and not _WRITE_WORDS.search(text):
        return DomainRoute(
            "calendar", 0.96, context, ("list_events",), True
        )
    if re.search(
        r"\b(?:move|change|update|make it|set it)\b"
        r"|\bmake\b.+\b(?:event|appointment)\b",
        text,
    ):
        return DomainRoute(
            "calendar",
            0.98,
            context,
            ("update_event", "request_clarification"),
            True,
        )
    return DomainRoute(
        "calendar",
        0.96,
        context,
        ("create_event", "request_clarification"),
        True,
    )


def _habit_route(
    text: str, context: tuple[RecentReference, ...]
) -> DomainRoute:
    if _READ_WORDS.search(text) and not _WRITE_WORDS.search(text):
        return DomainRoute("habits", 0.96, context, ("list_habits",), True)
    if re.search(r"\b(?:mark|complete|done)\b", text):
        actions = ("complete_habit", "request_clarification")
    elif re.search(r"\b(?:change|update|make it|set it)\b", text):
        actions = ("update_habit", "request_clarification")
    elif re.search(r"\barchive\b", text):
        actions = ("archive_habit", "request_clarification")
    else:
        actions = ("create_habit", "request_clarification")
    return DomainRoute("habits", 0.96, context, actions, True)


def _project_route(
    text: str, context: tuple[RecentReference, ...]
) -> DomainRoute:
    if _READ_WORDS.search(text) and not _WRITE_WORDS.search(text):
        return DomainRoute("projects", 0.96, context, ("list_projects",), True)
    if re.search(r"\barchive\b", text):
        actions = ("archive_project", "request_clarification")
    elif re.search(r"\b(?:change|update|edit|rename)\b", text):
        actions = ("update_project", "request_clarification")
    else:
        actions = ("create_project", "request_clarification")
    return DomainRoute("projects", 0.96, context, actions, True)


def _note_route(
    text: str, context: tuple[RecentReference, ...]
) -> DomainRoute:
    if re.search(r"\b(?:conversation|chat|what we decided)\b", text):
        actions = ("create_conversation_note", "request_clarification")
    elif _READ_WORDS.search(text) and not _WRITE_WORDS.search(text):
        actions = ("search_notes", "request_clarification")
    elif re.search(r"\b(?:change|update|edit|rename|link|attach)\b", text):
        actions = ("update_note", "request_clarification")
    else:
        actions = ("create_note", "request_clarification")
    return DomainRoute("notes", 0.95, context, actions, True)
