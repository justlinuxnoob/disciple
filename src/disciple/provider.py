"""Provider-neutral interface for OpenAI-compatible language models."""

from __future__ import annotations

import json
import os
import socket
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from urllib.parse import urlparse
from typing import Any, Callable, Mapping, Protocol

from disciple import __version__
from disciple.model_profiles import (
    ModelCapabilityProfile,
    model_capability_profile,
)


DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-20b"


class ProviderError(RuntimeError):
    """A configuration, network, or provider response error safe for the UI."""

    def __init__(self, message: str, *, kind: str = "provider") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True, slots=True)
class ProviderControlResponse:
    text: str
    request_count: int
    control_mode: str
    fell_back: bool = False


def friendly_provider_message(error: ProviderError) -> str:
    """One plain sentence and one next step for a failed model request."""
    return {
        "authentication": (
            "The AI provider rejected the API key. Check it in Settings."
        ),
        "rate_limit": (
            "The AI provider is limiting requests right now. "
            "Try again in a moment."
        ),
        "timeout": "The model request timed out. Try again.",
        "server": (
            "The AI provider is unavailable right now. Try again in a moment."
        ),
        "network": (
            "Disciple could not reach the AI provider. Check the network "
            "or the base URL in Settings."
        ),
        "invalid_base_url": (
            "The provider base URL is invalid. Fix it in Settings."
        ),
        "model": (
            "The selected model is missing or unsupported. "
            "Choose another model in Settings."
        ),
        "configuration": (
            "No AI provider is configured. Open Settings to set one up."
        ),
        "response": (
            "The model returned an unusable response. Try again."
        ),
        "tool_unsupported": (
            "That model could not follow Disciple's action format. "
            "Try again, or choose another model in Settings."
        ),
        # Never surface raw provider or tool-plumbing detail to the user.
        "provider": (
            "The AI provider rejected the request. Try again, or choose "
            "another model in Settings."
        ),
    }.get(error.kind, "The AI request failed. Try again.")


def connection_status_message(error: ProviderError | None = None) -> str:
    if error is None:
        return "Connected successfully."
    return {
        "authentication": "Invalid API key.",
        "rate_limit": "Rate limited by the provider.",
        "timeout": "The connection test timed out.",
        "server": "The provider server is unavailable.",
        "network": "The provider server is unavailable.",
        "invalid_base_url": "The base URL is invalid.",
        "model": "The model is missing or unsupported.",
        "configuration": "No API key is configured.",
    }.get(error.kind, f"Provider error: {error}")


class LLMProvider(Protocol):
    @property
    def configured(self) -> bool: ...

    def chat(self, messages: list[dict[str, str]]) -> str: ...

    def control(self, messages: list[dict[str, str]]) -> str: ...


class StreamingLLMProvider(LLMProvider, Protocol):
    def stream_chat(
        self,
        messages: list[dict[str, str]],
        cancellation: CancellationToken,
    ) -> Iterator[str]: ...


class CancellationToken:
    """Thread-safe cancellation that can also close an active response."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._close: Callable[[], None] | None = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            close = self._close
            self._close = None
        if close is not None:
            try:
                close()
            except OSError:
                pass

    def attach(self, close: Callable[[], None]) -> None:
        with self._lock:
            if self._event.is_set():
                should_close = True
            else:
                self._close = close
                should_close = False
        if should_close:
            close()

    def detach(self) -> None:
        with self._lock:
            self._close = None


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    base_url: str
    api_key: str = field(repr=False)
    model: str
    provider_type: str = "groq"
    credential_source: str = "none"
    environment_overrides: tuple[str, ...] = ()
    credential_error: str | None = None
    model_metadata: Mapping[str, Any] | None = field(
        default=None, repr=False, compare=False
    )

    @classmethod
    def from_environment(cls) -> ProviderConfig:
        base_url = os.environ.get(
            "DISCIPLE_LLM_BASE_URL", DEFAULT_BASE_URL
        ).strip()
        api_key = os.environ.get(
            "DISCIPLE_LLM_API_KEY",
            os.environ.get("GROQ_API_KEY", ""),
        ).strip()
        model = os.environ.get(
            "DISCIPLE_LLM_MODEL",
            os.environ.get("GROQ_MODEL", DEFAULT_MODEL),
        ).strip()
        overrides = tuple(
            name
            for name in (
                "DISCIPLE_LLM_BASE_URL",
                "DISCIPLE_LLM_API_KEY",
                "GROQ_API_KEY",
                "DISCIPLE_LLM_MODEL",
                "GROQ_MODEL",
            )
            if os.environ.get(name)
        )
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            provider_type="groq",
            credential_source="environment" if api_key else "none",
            environment_overrides=overrides,
        )

    @property
    def configured(self) -> bool:
        return bool(
            self.base_url
            and self.model
            and (self.api_key or self.provider_type == "custom")
        )


@dataclass(frozen=True, slots=True)
class OpenAICompatibleProvider:
    config: ProviderConfig | None = None
    timeout_seconds: float = 45.0

    @property
    def configured(self) -> bool:
        return (self.config or ProviderConfig.from_environment()).configured

    def chat(self, messages: list[dict[str, str]]) -> str:
        return self._complete(messages)

    def control(self, messages: list[dict[str, str]]) -> str:
        return self._complete(messages)

    @property
    def supports_native_tools(self) -> bool:
        """Compatibility property backed by the model capability profile."""
        return self.capability_profile.native_tool_calling

    @property
    def capability_profile(self) -> ModelCapabilityProfile:
        config = self.config or ProviderConfig.from_environment()
        return model_capability_profile(
            config.model, metadata=config.model_metadata
        )

    def select_action(
        self,
        messages: list[dict[str, str]],
        tools: list[dict[str, object]],
    ) -> ProviderControlResponse:
        """Use the profiled control mode with one bounded fallback."""
        profile = self.capability_profile
        if (
            not profile.native_tool_calling
            or profile.preferred_control_mode != "native_tools"
        ):
            return ProviderControlResponse(
                self.control(messages), 1, "json"
            )
        try:
            text = self._complete(
                messages,
                tools=tools[: profile.maximum_recommended_tools],
                tool_choice="required",
                temperature=0,
            )
            return ProviderControlResponse(text, 1, "native_tools")
        except ProviderError as exc:
            if exc.kind != "tool_unsupported" or not profile.json_mode:
                raise
            return ProviderControlResponse(
                self.control(messages),
                2,
                "json",
                fell_back=True,
            )

    def control_action(
        self,
        messages: list[dict[str, str]],
        tools: list[dict[str, object]],
    ) -> str:
        """Return one native tool call normalized to Control JSON.

        A model that answers with its own reasoning channel instead of a
        listed tool makes the provider reject the request. That is a
        structural incompatibility, not a transient failure, so it falls back
        to plain text mode exactly once rather than failing the action.
        """
        return self.select_action(messages, tools).text

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        cancellation: CancellationToken,
    ) -> Iterator[str]:
        request = self._build_request(messages, stream=True)
        response = None
        try:
            response = urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            )
            cancellation.attach(response.close)
            for raw_line in response:
                if cancellation.cancelled:
                    break
                try:
                    line = raw_line.decode("utf-8").strip()
                except UnicodeDecodeError as exc:
                    raise ProviderError(
                        "The model provider returned an unreadable stream.",
                        kind="response",
                    ) from exc
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    payload = json.loads(data)
                    content = payload["choices"][0]["delta"].get("content")
                except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                    raise ProviderError(
                        "The model provider returned a malformed stream.",
                        kind="response",
                    ) from exc
                if isinstance(content, str) and content:
                    yield content
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except (TimeoutError, socket.timeout) as exc:
            if not cancellation.cancelled:
                raise ProviderError(
                    "The model request timed out. Try again.", kind="timeout"
                ) from exc
        except urllib.error.URLError as exc:
            if not cancellation.cancelled:
                reason = getattr(exc, "reason", exc)
                if isinstance(reason, (TimeoutError, socket.timeout)):
                    raise ProviderError(
                        "The model request timed out. Try again.", kind="timeout"
                    ) from exc
                raise ProviderError(
                    f"Could not reach the model provider: {reason}",
                    kind="network",
                ) from exc
        except OSError as exc:
            if not cancellation.cancelled:
                raise ProviderError(
                    f"The provider stream disconnected: {exc}",
                    kind="network",
                ) from exc
        finally:
            cancellation.detach()
            if response is not None:
                response.close()

    def test_connection(self) -> None:
        self._complete(
            [{"role": "user", "content": "Reply OK."}],
            max_tokens=1,
        )

    def list_models(self) -> list[str]:
        """Return model IDs from the provider's non-billable models endpoint."""
        config = self.config or ProviderConfig.from_environment()
        self._validate_config(config, require_model=False)
        endpoint = config.base_url.rstrip("/")
        if endpoint.endswith("/chat/completions"):
            endpoint = endpoint[: -len("/chat/completions")]
        request = urllib.request.Request(
            f"{endpoint}/models",
            headers=self._headers(config),
            method="GET",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise ProviderError(
                    "The model-list request timed out.", kind="timeout"
                ) from exc
            raise ProviderError(
                f"Could not reach the model provider: {reason}", kind="network"
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise ProviderError(
                "The model-list request timed out.", kind="timeout"
            ) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderError(
                "The provider returned a malformed model list.", kind="response"
            ) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ProviderError(
                "The provider returned a malformed model list.", kind="response"
            )
        models = {
            item["id"].strip()
            for item in payload["data"]
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and item["id"].strip()
        }
        if not models:
            raise ProviderError(
                "The provider returned no usable model IDs.", kind="response"
            )
        return sorted(models, key=str.casefold)

    def _complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        tools: list[dict[str, object]] | None = None,
        tool_choice: str | None = None,
        temperature: int | float | None = None,
    ) -> str:
        request = self._build_request(
            messages,
            max_tokens=max_tokens,
            tools=tools,
            tool_choice=tool_choice,
            temperature=temperature,
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise ProviderError(
                    "The model request timed out. Try again.", kind="timeout"
                ) from exc
            raise ProviderError(
                f"Could not reach the model provider: {reason}", kind="network"
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise ProviderError(
                "The model request timed out. Try again.", kind="timeout"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ProviderError(
                "The model provider returned an unreadable response.",
                kind="response",
            ) from exc
        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "The model provider returned no chat message.", kind="response"
            ) from exc
        if tools is not None:
            tool_calls = message.get("tool_calls")
            if not isinstance(tool_calls, list) or not tool_calls:
                raise ProviderError(
                    "The model did not support the supplied local tools.",
                    kind="tool_unsupported",
                )
            if len(tool_calls) != 1:
                raise ProviderError(
                    "The action model did not return exactly one tool call.",
                    kind="response",
                )
            try:
                function = tool_calls[0]["function"]
                name = function["name"]
                arguments = function["arguments"]
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
            except (
                KeyError,
                TypeError,
                json.JSONDecodeError,
            ) as exc:
                raise ProviderError(
                    "The action model returned malformed tool arguments.",
                    kind="response",
                ) from exc
            if not isinstance(name, str) or not isinstance(arguments, dict):
                raise ProviderError(
                    "The action model returned malformed tool arguments.",
                    kind="response",
                )
            return json.dumps(
                {"tool": name, "arguments": arguments},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(
                "The model provider returned an empty message.", kind="response"
            )
        return content.strip()

    def _build_request(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = False,
        max_tokens: int | None = None,
        tools: list[dict[str, object]] | None = None,
        tool_choice: str | None = None,
        temperature: int | float | None = None,
    ) -> urllib.request.Request:
        config = self.config or ProviderConfig.from_environment()
        self._validate_config(config)
        endpoint = config.base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        payload: dict[str, object] = {
            "model": config.model,
            "messages": messages,
        }
        if stream:
            payload["stream"] = True
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if temperature is not None:
            payload["temperature"] = temperature
        body = json.dumps(payload).encode("utf-8")
        headers = self._headers(config)
        headers.update({
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
            "User-Agent": f"Disciple/{__version__}",
        })
        return urllib.request.Request(
            endpoint,
            data=body,
            method="POST",
            headers=headers,
        )

    @staticmethod
    def _validate_config(
        config: ProviderConfig, *, require_model: bool = True
    ) -> None:
        parsed = urlparse(config.base_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ProviderError(
                "The provider base URL is invalid.", kind="invalid_base_url"
            )
        if require_model and not config.model.strip():
            raise ProviderError(
                "The provider model name is missing.", kind="model"
            )
        if config.provider_type == "groq" and not config.api_key:
            raise ProviderError(
                "No provider API key is configured. Open AI Provider settings "
                "or set an environment override.",
                kind="configuration",
            )

    @staticmethod
    def _headers(config: ProviderConfig) -> dict[str, str]:
        headers = {"User-Agent": f"Disciple/{__version__}"}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key}"
        return headers

    @staticmethod
    def _http_error(exc: urllib.error.HTTPError) -> ProviderError:
        detail = ""
        try:
            error_payload = json.loads(exc.read().decode("utf-8"))
            detail = str(error_payload.get("error", {}).get("message", "")).strip()
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            pass
        message = detail or exc.reason or "The provider rejected the request."
        lowered = message.lower()
        if exc.code in {401, 403}:
            kind = "authentication"
        elif exc.code == 429:
            kind = "rate_limit"
        elif exc.code >= 500:
            kind = "server"
        elif exc.code == 400 and (
            "tool call validation" in lowered
            or "not in request.tools" in lowered
            or "tool_choice" in lowered
        ):
            # Some models answer a tools request with their own reasoning
            # channel, which the provider rejects. Recoverable in text mode.
            kind = "tool_unsupported"
        elif exc.code in {400, 404, 422} and "model" in lowered:
            kind = "model"
        else:
            kind = "provider"
        return ProviderError(
            f"The model provider returned HTTP {exc.code}: {message}",
            kind=kind,
        )
