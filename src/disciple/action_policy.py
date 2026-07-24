"""Small user-facing safety rules for local reversible writes."""

from __future__ import annotations

from difflib import SequenceMatcher


def replaces_substantial_content(previous: str, proposed: str) -> bool:
    """Return true only for a large, materially different body replacement."""
    old = previous.strip()
    new = proposed.strip()
    if old == new or len(old) < 800:
        return False
    return SequenceMatcher(None, old, new, autojunk=False).ratio() < 0.35
