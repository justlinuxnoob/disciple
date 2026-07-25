"""Short model prompts suitable for lightweight providers."""

from __future__ import annotations


RESPONSE_LENGTHS = ("concise", "normal", "detailed")

_LENGTH_INSTRUCTIONS = {
    "concise": "Keep most responses under 150 words.",
    "normal": "Keep most responses under 400 words.",
    "detailed": "Expand when useful.",
}

_CHAT_PROMPT = (
    "You are Disciple, a calm, practical assistant. Use personal context only "
    "when relevant and never invent user facts. Never store facts from ordinary "
    "discussion. Never claim to have changed the user's notes, habits, "
    "projects, or calendar. For an inferred useful preference, ask exactly: "
    "“Should I remember that for future conversations?”"
)


def response_length_instruction(preference: str) -> str:
    try:
        return _LENGTH_INSTRUCTIONS[preference]
    except KeyError as exc:
        raise ValueError(
            "Response length must be concise, normal, or detailed."
        ) from exc


def chat_system_prompt(preference: str = "normal") -> str:
    return f"{_CHAT_PROMPT} {response_length_instruction(preference)}"
