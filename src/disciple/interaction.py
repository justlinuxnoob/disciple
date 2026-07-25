"""Small deterministic interaction policies shared by GTK views and tests."""

from __future__ import annotations

ADAPTIVE_SIDEBAR_WIDTH = 700


def chat_enter_action(
    *, is_enter: bool, shift: bool, alt_or_super: bool = False
) -> str:
    if not is_enter or alt_or_super:
        return "none"
    return "newline" if shift else "send"


def adaptive_sidebar_collapsed(width: int) -> bool:
    return width < ADAPTIVE_SIDEBAR_WIDTH


def page_shortcut(key: str, *, control: bool, shift: bool) -> str:
    if not control or shift:
        return "none"
    normalized = key.lower()
    if normalized == "n":
        return "new"
    if normalized == "f":
        return "find"
    return "none"
