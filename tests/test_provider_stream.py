from __future__ import annotations

import io
import json
import urllib.error

import pytest

from disciple.provider import (
    CancellationToken,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
)


class FakeResponse:
    def __init__(self, lines: list[bytes]) -> None:
        self.lines = lines
        self.closed = False

    def __iter__(self):
        return iter(self.lines)

    def close(self) -> None:
        self.closed = True


def configured_provider() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        ProviderConfig(
            base_url="https://provider.test/v1",
            api_key="test-only",
            model="small-model",
        )
    )


def test_openai_compatible_sse_chunks_are_assembled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = FakeResponse(
        [
            b'data: {"choices":[{"delta":{"content":"Calm"}}]}\n',
            b'data: {"choices":[{"delta":{"content":" answer"}}]}\n',
            b"data: [DONE]\n",
        ]
    )
    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **kwargs: response)

    chunks = list(
        configured_provider().stream_chat([], CancellationToken())
    )

    assert chunks == ["Calm", " answer"]
    assert response.closed


def test_stream_rejects_malformed_provider_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = FakeResponse([b"data: not-json\n"])
    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **kwargs: response)

    with pytest.raises(ProviderError, match="malformed stream") as error:
        list(configured_provider().stream_chat([], CancellationToken()))

    assert error.value.kind == "response"


def test_connection_error_categories_authentication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = json.dumps({"error": {"message": "bad key"}}).encode()
    error = urllib.error.HTTPError(
        "https://provider.test",
        401,
        "Unauthorized",
        {},
        io.BytesIO(payload),
    )

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr("urllib.request.urlopen", fail)

    with pytest.raises(ProviderError) as raised:
        configured_provider().test_connection()

    assert raised.value.kind == "authentication"
    assert "bad key" in str(raised.value)
