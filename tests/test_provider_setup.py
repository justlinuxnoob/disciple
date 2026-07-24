from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

from disciple.backup import build_backup
from disciple.credentials import (
    ACCOUNT_NAME,
    SERVICE_NAME,
    CredentialError,
    CredentialStore,
)
from disciple.db import Database
from disciple.provider import (
    DEFAULT_BASE_URL,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
    connection_status_message,
)
from disciple.settings import (
    AppSettings,
    load_settings,
    provider_config,
    save_settings,
)


class FakeKeyring:
    def __init__(self, *, fail: bool = False) -> None:
        self.values: dict[tuple[str, str], str] = {}
        self.fail = fail

    def get_password(self, service: str, username: str) -> str | None:
        if self.fail:
            raise RuntimeError("keyring unavailable")
        return self.values.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        if self.fail:
            raise RuntimeError("keyring unavailable")
        self.values[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if self.fail:
            raise RuntimeError("keyring unavailable")
        self.values.pop((service, username), None)


class JsonResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()


@pytest.fixture(autouse=True)
def clear_provider_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "GROQ_API_KEY",
        "GROQ_MODEL",
        "DISCIPLE_LLM_API_KEY",
        "DISCIPLE_LLM_BASE_URL",
        "DISCIPLE_LLM_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_save_and_load_non_secret_provider_settings() -> None:
    database = Database(":memory:")
    saved = AppSettings(
        provider_type="custom",
        base_url="http://127.0.0.1:8080/v1",
        model="local-model",
        timezone="Europe/Vilnius",
        response_length="concise",
    )
    save_settings(database, saved)

    assert load_settings(database) == saved
    database.close()


def test_mocked_keyring_storage_and_retrieval() -> None:
    backend = FakeKeyring()
    credentials = CredentialStore(backend)

    credentials.save("secret-value")
    result = credentials.resolve()

    assert result.key == "secret-value"
    assert result.source == "keyring"
    assert backend.values[(SERVICE_NAME, ACCOUNT_NAME)] == "secret-value"
    assert "secret-value" not in repr(result)
    assert "secret-value" not in repr(
        ProviderConfig(DEFAULT_BASE_URL, result.key, "test-model")
    )


def test_api_key_is_never_written_to_sqlite(tmp_path: Path) -> None:
    database_path = tmp_path / "disciple.db"
    database = Database(database_path)
    credentials = CredentialStore(FakeKeyring())
    credentials.save("sqlite-forbidden-secret")
    save_settings(
        database,
        AppSettings(provider_type="groq", model="test-model"),
    )

    setting_values = [
        row["value"]
        for row in database.connection.execute("SELECT value FROM settings")
    ]
    database.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    assert "sqlite-forbidden-secret" not in setting_values
    assert b"sqlite-forbidden-secret" not in database_path.read_bytes()
    database.close()


def test_api_key_is_excluded_from_backups() -> None:
    database = Database(":memory:")
    database.set_setting("llm_api_key", "backup-forbidden-secret")

    payload = build_backup(database)

    assert "backup-forbidden-secret" not in json.dumps(payload)
    assert all(
        "key" not in row["key"].lower()
        for row in payload["data"]["settings"]
    )
    database.close()


def test_clearing_credentials_removes_keyring_and_session_keys() -> None:
    backend = FakeKeyring()
    credentials = CredentialStore(backend)
    credentials.save("saved-secret")
    credentials.save("temporary-secret", session_only=True)

    credentials.clear()

    assert credentials.resolve().available is False
    assert (SERVICE_NAME, ACCOUNT_NAME) not in backend.values


def test_environment_variables_override_keyring_and_app_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(":memory:")
    credentials = CredentialStore(FakeKeyring())
    credentials.save("saved-secret")
    save_settings(
        database,
        AppSettings(
            provider_type="custom",
            base_url="http://saved.test/v1",
            model="saved-model",
        ),
    )
    monkeypatch.setenv("DISCIPLE_LLM_API_KEY", "environment-secret")
    monkeypatch.setenv("DISCIPLE_LLM_BASE_URL", "https://environment.test/v1")
    monkeypatch.setenv("DISCIPLE_LLM_MODEL", "environment-model")

    config = provider_config(database, credentials)

    assert config.api_key == "environment-secret"
    assert config.base_url == "https://environment.test/v1"
    assert config.model == "environment-model"
    assert config.credential_source == "environment"
    assert set(config.environment_overrides) == {
        "DISCIPLE_LLM_API_KEY",
        "DISCIPLE_LLM_BASE_URL",
        "DISCIPLE_LLM_MODEL",
    }
    database.close()


def test_groq_environment_key_selects_groq_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(":memory:")
    save_settings(
        database,
        AppSettings(
            provider_type="custom",
            base_url="http://local.test/v1",
            model="saved-model",
        ),
    )
    monkeypatch.setenv("GROQ_API_KEY", "groq-environment-secret")

    config = provider_config(database, CredentialStore(FakeKeyring()))

    assert config.provider_type == "groq"
    assert config.base_url == DEFAULT_BASE_URL
    assert config.configured
    database.close()


def test_session_only_fallback_never_uses_failing_keyring() -> None:
    credentials = CredentialStore(FakeKeyring(fail=True))

    with pytest.raises(CredentialError):
        credentials.save("temporary-secret")

    credentials.save("temporary-secret", session_only=True)
    assert credentials.resolve().source == "session"
    assert credentials.resolve().key == "temporary-secret"
    credentials.clear()
    assert credentials.resolve().available is False


def test_provider_changes_apply_without_restart() -> None:
    database = Database(":memory:")
    credentials = CredentialStore(FakeKeyring())
    credentials.save("first-secret")
    first = provider_config(database, credentials)

    save_settings(
        database,
        AppSettings(
            provider_type="custom",
            base_url="http://localhost:8080/v1",
            model="second-model",
        ),
    )
    credentials.save("second-secret")
    second = provider_config(database, credentials)

    assert first.model != second.model
    assert second.base_url == "http://localhost:8080/v1"
    assert second.model == "second-model"
    assert second.api_key == "second-secret"
    database.close()


def test_connection_test_success_uses_small_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    def open_request(request, timeout):
        captured["body"] = json.loads(request.data)
        return JsonResponse(
            {"choices": [{"message": {"content": "OK"}}]}
        )

    monkeypatch.setattr("urllib.request.urlopen", open_request)
    provider = OpenAICompatibleProvider(
        ProviderConfig(
            base_url="https://provider.test/v1",
            api_key="test-secret",
            model="test-model",
        )
    )

    provider.test_connection()

    assert captured["body"]["max_tokens"] == 1
    assert connection_status_message() == "Connected successfully."


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("authentication", "Invalid API key"),
        ("rate_limit", "Rate limited"),
        ("timeout", "timed out"),
        ("server", "server is unavailable"),
        ("invalid_base_url", "base URL is invalid"),
        ("model", "missing or unsupported"),
        ("provider", "Provider error"),
    ],
)
def test_connection_status_covers_common_failures(
    kind: str, expected: str
) -> None:
    message = connection_status_message(ProviderError("detail", kind=kind))
    assert expected in message


def test_invalid_base_url_and_missing_model_are_classified() -> None:
    invalid_url = OpenAICompatibleProvider(
        ProviderConfig("not-a-url", "secret", "model")
    )
    with pytest.raises(ProviderError) as url_error:
        invalid_url.test_connection()
    assert url_error.value.kind == "invalid_base_url"

    missing_model = OpenAICompatibleProvider(
        ProviderConfig("https://provider.test/v1", "secret", "")
    )
    with pytest.raises(ProviderError) as model_error:
        missing_model.test_connection()
    assert model_error.value.kind == "model"


def test_timeout_is_classified(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr("urllib.request.urlopen", timeout)
    provider = OpenAICompatibleProvider(
        ProviderConfig(
            "https://provider.test/v1",
            "secret",
            "model",
        )
    )
    with pytest.raises(ProviderError) as error:
        provider.test_connection()
    assert error.value.kind == "timeout"
