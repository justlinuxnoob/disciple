"""Deterministic, bounded personal context built from opted-in notes."""

from __future__ import annotations

from dataclasses import dataclass

from disciple.db import Database, Note


@dataclass(frozen=True, slots=True)
class ContextLimits:
    max_always_notes: int = 5
    max_relevant_notes: int = 3
    max_tokens: int = 600
    characters_per_token: int = 4

    @property
    def max_characters(self) -> int:
        return self.max_tokens * self.characters_per_token


class ContextBuilder:
    def __init__(
        self,
        database: Database,
        limits: ContextLimits | None = None,
    ) -> None:
        self.database = database
        self.limits = limits or ContextLimits()

    def build(self, message: str) -> str:
        always = self.database.list_always_context_notes(
            self.limits.max_always_notes
        )
        relevant = self.database.search_context_notes(
            message,
            limit=self.limits.max_relevant_notes,
            exclude_ids=tuple(note.id for note in always),
        )
        sections: list[tuple[str, list[Note]]] = []
        if always:
            sections.append(("[Personal context]", always))
        if relevant:
            sections.append(("[Relevant notes]", relevant))
        if not sections:
            return ""

        remaining = self.limits.max_characters
        output: list[str] = []
        for heading, notes in sections:
            heading_cost = len(heading) + (2 if output else 1)
            if remaining <= heading_cost:
                break
            if output:
                output.append("")
                remaining -= 1
            output.append(heading)
            remaining -= len(heading) + 1
            for note in notes:
                line = self._note_line(note)
                if remaining <= 4:
                    break
                rendered = self._truncate(line, remaining - 1)
                if not rendered:
                    break
                output.append(rendered)
                remaining -= len(rendered) + 1
        return "\n".join(output).rstrip()

    @staticmethod
    def _note_line(note: Note) -> str:
        body = " ".join(note.body.split())
        if body:
            return f"- {note.title}: {body}"
        return f"- {note.title}"

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if limit <= 0:
            return ""
        if len(text) <= limit:
            return text
        if limit <= 3:
            return "." * limit
        shortened = text[: limit - 1].rstrip()
        boundary = shortened.rfind(" ")
        if boundary >= max(2, len(shortened) // 2):
            shortened = shortened[:boundary]
        return shortened.rstrip(" ,.;:") + "…"

