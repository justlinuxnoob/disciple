"""Safe, readable plain-text rendering for common assistant Markdown."""

from __future__ import annotations

import re


def readable_markdown(value: str) -> str:
    lines: list[str] = []
    in_fence = False
    for raw in value.splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
            line = re.sub(r"^\s*[-*]\s+", "• ", line)
            line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", line)
            line = line.replace("**", "").replace("__", "")
            line = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", line)
            line = line.replace("`", "")
        lines.append(line)
    return "\n".join(lines).strip()
