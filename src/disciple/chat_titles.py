"""Deterministic local chat titles."""

from __future__ import annotations

import re


def derive_chat_title(message: str, *, max_length: int = 48) -> str:
    """Return a compact title without contacting a model."""
    text = re.sub(r"\s+", " ", message).strip()
    if not text:
        return "New chat"
    if len(text) <= max_length:
        return text
    shortened = text[: max_length + 1]
    boundary = shortened.rfind(" ")
    if boundary >= max(12, max_length // 2):
        shortened = shortened[:boundary]
    else:
        shortened = text[:max_length]
    return shortened.rstrip(" .,;:!?-") + "…"
