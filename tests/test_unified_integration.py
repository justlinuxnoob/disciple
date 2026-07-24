from __future__ import annotations

import io
import json
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.chat_events import (
    decode_event,
    encode_activity,
    encode_proposal,
    pending_from_event,
)
from disciple.control import PendingAction
from disciple.db import Database
from disciple.provider import OpenAICompatibleProvider, ProviderConfig, ProviderError
from disciple.settings import AppSettings, load_settings, save_settings


class JsonResponse:
    def __init__(self, payload: object) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()


def test_action_events_share_and_reload_from_normal_chat_session() -> None:
    database = Database(":memory:")
    session_id = database.default_chat_session()
    database.add_chat_message(session_id, "user", "Create a note called Ideas.")
    activity = database.add_chat_message(
        session_id, "system", encode_activity("Understanding request")
    )
    pending = PendingAction(
        tool="create_event",
        arguments={
            "title": "Dentist",
            "start": datetime(
                2026, 8, 4, 14, 0, tzinfo=ZoneInfo("Europe/Vilnius")
            ),
        },
        changes=("Schedule “Dentist” on Tuesday, August 4 at 2:00 PM",),
    )
    proposal = database.add_chat_message(
        session_id, "system", encode_proposal(pending)
    )

    history = database.list_chat_messages(session_id)
    assert [message.id for message in history] == [
        history[0].id,
        activity.id,
        proposal.id,
    ]
    event = decode_event(history[-1].content)
    assert event is not None
    restored = pending_from_event(event)
    assert restored == pending
    database.close()


def test_groq_model_list_parsing_and_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def open_request(request, timeout):
        captured["url"] = request.full_url
        captured["authorization"] = request.headers.get("Authorization")
        return JsonResponse(
            {"data": [{"id": "z-model"}, {"id": "a-model"}, {"id": "a-model"}]}
        )

    monkeypatch.setattr("urllib.request.urlopen", open_request)
    provider = OpenAICompatibleProvider(
        ProviderConfig(
            "https://api.groq.com/openai/v1",
            "secret",
            "a-model",
            provider_type="groq",
        )
    )

    assert provider.list_models() == ["a-model", "z-model"]
    assert captured["url"] == "https://api.groq.com/openai/v1/models"
    assert captured["authorization"] == "Bearer secret"


def test_custom_model_discovery_allows_no_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout: JsonResponse({"data": [{"id": "local"}]}),
    )
    config = ProviderConfig(
        "http://127.0.0.1:8080/v1",
        "",
        "local",
        provider_type="custom",
    )

    assert config.configured
    assert OpenAICompatibleProvider(config).list_models() == ["local"]


def test_custom_chat_allows_no_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def open_request(request, timeout):
        captured["authorization"] = request.headers.get("Authorization")
        return JsonResponse(
            {"choices": [{"message": {"content": "Local reply"}}]}
        )

    monkeypatch.setattr("urllib.request.urlopen", open_request)
    config = ProviderConfig(
        "http://127.0.0.1:8080/v1",
        "",
        "local",
        provider_type="custom",
    )
    answer = OpenAICompatibleProvider(config).chat(
        [{"role": "user", "content": "Hello"}]
    )
    assert answer == "Local reply"
    assert captured["authorization"] is None


@pytest.mark.parametrize(
    ("failure", "kind"),
    [
        (TimeoutError(), "timeout"),
        (
            urllib.error.HTTPError(
                "https://provider.test/v1/models",
                401,
                "Unauthorized",
                {},
                io.BytesIO(b'{"error":{"message":"bad key"}}'),
            ),
            "authentication",
        ),
    ],
)
def test_model_discovery_common_failures(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, kind: str
) -> None:
    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr("urllib.request.urlopen", fail)
    provider = OpenAICompatibleProvider(
        ProviderConfig("https://provider.test/v1", "secret", "manual")
    )
    with pytest.raises(ProviderError) as error:
        provider.list_models()
    assert error.value.kind == kind


def test_malformed_model_list_rejected_and_manual_model_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout: JsonResponse({"models": ["unexpected"]}),
    )
    config = ProviderConfig(
        "https://provider.test/v1", "secret", "manual-fallback"
    )
    with pytest.raises(ProviderError) as error:
        OpenAICompatibleProvider(config).list_models()
    assert error.value.kind == "response"
    assert config.model == "manual-fallback"


@pytest.mark.parametrize("appearance", ["system", "light", "dark"])
def test_appearance_preference_persistence(appearance: str) -> None:
    database = Database(":memory:")
    save_settings(database, AppSettings(appearance=appearance))
    assert load_settings(database).appearance == appearance
    assert database.get_setting("appearance") == appearance
    database.close()
