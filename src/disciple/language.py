"""Focused normalization and short-reply parsing shared by local workflows."""

from __future__ import annotations

import re


_ACKNOWLEDGEMENTS = frozenset(
    {
        "yes",
        "yep",
        "yeah",
        "yup",
        "sure",
        "ok",
        "okay",
        "alright",
        "fine",
        "great",
        "perfect",
        "sounds good",
    }
)
_GO_AHEAD = frozenset(
    {
        "do it",
        "go ahead",
        "set it",
        "add it",
        "create it",
        "save it",
        "schedule it",
        "please do",
        "confirm",
        "make it so",
    }
)
_REJECTIONS = frozenset(
    {
        "no",
        "nope",
        "nah",
        "not now",
        "not yet",
        "never mind",
        "nevermind",
        "cancel",
        "forget it",
        "skip it",
        "no thanks",
        "maybe later",
    }
)
_DELEGATIONS = (
    "i trust you",
    "you choose",
    "choose for me",
    "you decide",
    "your call",
    "use your judgment",
    "put it in my calendar",
)


def normalize_human_text(value: str) -> str:
    """Normalize quotes, apostrophes, punctuation spacing, casing, and space."""
    folded = (
        value.replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("—", "-")
        .replace("–", "-")
    )
    folded = " ".join(folded.strip().split())
    return folded.casefold()


def normalized_words(value: str) -> tuple[str, ...]:
    return tuple(
        re.findall(r"[a-z0-9]+(?:'[a-z]+)?", normalize_human_text(value))
    )


def is_acceptance(value: str) -> bool:
    text = normalize_human_text(value).strip(" .,!-")
    if not text or len(text) > 80:
        return False
    if text in _ACKNOWLEDGEMENTS or text in _GO_AHEAD:
        return True
    if any(text == item for item in _DELEGATIONS):
        return True
    for acknowledgement in _ACKNOWLEDGEMENTS:
        if text.startswith(acknowledgement + " "):
            remainder = text[len(acknowledgement) :].strip(" ,.!-")
            if remainder in _GO_AHEAD:
                return True
    return False


def is_rejection(value: str) -> bool:
    return normalize_human_text(value).strip(" .,!-") in _REJECTIONS


def is_delegation(value: str) -> bool:
    text = normalize_human_text(value)
    return any(item in text for item in _DELEGATIONS)


def extract_ordinal(value: str) -> int | None:
    text = normalize_human_text(value)
    for word, index in (
        ("first", 0),
        ("1st", 0),
        ("second", 1),
        ("2nd", 1),
        ("third", 2),
        ("3rd", 2),
        ("fourth", 3),
        ("4th", 3),
    ):
        if re.search(rf"\b{re.escape(word)}\b", text):
            return index
    return None


def extract_clock_reply(value: str) -> dict[str, object] | None:
    text = normalize_human_text(value)
    match = re.search(
        r"\b(?:make it\s+|set it\s+|use\s+|at\s+)?(?P<hour>\d{1,2})"
        r"(?::(?P<minute>\d{2}))?\s*(?P<period>am|pm)?\b",
        text,
    )
    if match is None:
        return None
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or "0")
    if not 1 <= hour <= 12 or not 0 <= minute <= 59:
        return None
    return {
        "hour": hour,
        "minute": minute,
        "period": match.group("period").upper()
        if match.group("period")
        else None,
    }

