"""Compatibility wrapper for the original Milestone 1 Groq client."""

from __future__ import annotations

from dataclasses import dataclass

from disciple.provider import OpenAICompatibleProvider, ProviderError


@dataclass(frozen=True, slots=True)
class GroqClient:
    timeout_seconds: float = 45.0

    def complete(self, messages: list[dict[str, str]]) -> str:
        return OpenAICompatibleProvider(
            timeout_seconds=self.timeout_seconds
        ).chat(messages)


GroqError = ProviderError
