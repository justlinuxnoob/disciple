"""Provider-neutral streamed chat assembly."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from disciple.provider import (
    CancellationToken,
    LLMProvider,
    ProviderError,
    friendly_provider_message,
)


@dataclass(frozen=True, slots=True)
class StreamResult:
    text: str
    stopped: bool
    error: str | None = None


def bounded_history(
    messages: list[dict[str, str]],
    *,
    max_messages: int = 24,
    max_message_chars: int = 4_000,
    max_total_chars: int = 16_000,
) -> list[dict[str, str]]:
    """Cap the conversation payload so long chats stay cheap to resend.

    Keeps the newest messages, truncates oversized ones, and enforces a
    total character budget. Stored history is never modified.
    """
    recent = messages[-max_messages:]
    result: list[dict[str, str]] = []
    total = 0
    for message in reversed(recent):
        content = message.get("content", "")
        if len(content) > max_message_chars:
            content = content[:max_message_chars].rstrip() + "…"
        if total + len(content) > max_total_chars and result:
            break
        total += len(content)
        result.append({"role": message.get("role", ""), "content": content})
    result.reverse()
    return result


def stream_chat_response(
    provider: LLMProvider,
    messages: list[dict[str, str]],
    cancellation: CancellationToken,
    on_delta: Callable[[str], None],
) -> StreamResult:
    """Assemble one response, preserving text on stop or provider failure."""
    parts: list[str] = []
    try:
        stream = getattr(provider, "stream_chat", None)
        if callable(stream):
            for delta in stream(messages, cancellation):
                if cancellation.cancelled:
                    break
                parts.append(delta)
                on_delta(delta)
        elif not cancellation.cancelled:
            answer = provider.chat(messages)
            parts.append(answer)
            on_delta(answer)
    except ProviderError as exc:
        return StreamResult(
            text="".join(parts),
            stopped=cancellation.cancelled,
            error=(
                None
                if cancellation.cancelled
                else friendly_provider_message(exc)
            ),
        )
    except Exception:
        return StreamResult(
            text="".join(parts),
            stopped=cancellation.cancelled,
            error=(
                None
                if cancellation.cancelled
                else "An unexpected provider error interrupted the response."
            ),
        )
    return StreamResult(
        text="".join(parts),
        stopped=cancellation.cancelled,
    )
