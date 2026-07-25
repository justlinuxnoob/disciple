from __future__ import annotations

import json
from pathlib import Path

import pytest

from disciple.backup import BackupError, build_backup, export_backup, restore_backup
from disciple.chat_stream import stream_chat_response
from disciple.chat_titles import derive_chat_title
from disciple.db import Database
from disciple.prompts import chat_system_prompt
from disciple.provider import CancellationToken, ProviderError
from disciple.settings import AppSettings, load_settings, provider_config, save_settings


class StreamingFake:
    configured = True

    def __init__(self, chunks: list[str], error: str | None = None) -> None:
        self.chunks = chunks
        self.error = error

    def chat(self, messages: list[dict[str, str]]) -> str:
        raise AssertionError("Streaming should be preferred.")

    def control(self, messages: list[dict[str, str]]) -> str:
        raise AssertionError("Not used.")

    def stream_chat(self, messages, cancellation):
        yield from self.chunks
        if self.error:
            raise ProviderError(self.error, kind="network")


def test_streamed_response_assembly() -> None:
    deltas: list[str] = []
    result = stream_chat_response(
        StreamingFake(["Hello", " calm", " world."]),
        [],
        CancellationToken(),
        deltas.append,
    )
    assert result.text == "Hello calm world."
    assert deltas == ["Hello", " calm", " world."]
    assert result.error is None


def test_stream_cancellation_preserves_partial_response() -> None:
    token = CancellationToken()
    deltas: list[str] = []

    def stop_after_first(delta: str) -> None:
        deltas.append(delta)
        token.cancel()

    result = stream_chat_response(
        StreamingFake(["partial", " ignored"]),
        [],
        token,
        stop_after_first,
    )
    assert result.text == "partial"
    assert result.stopped
    assert deltas == ["partial"]


def test_stream_error_preserves_partial_response() -> None:
    result = stream_chat_response(
        StreamingFake(["kept"], error="Provider disconnected."),
        [],
        CancellationToken(),
        lambda _delta: None,
    )
    assert result.text == "kept"
    # Failures surface as one plain sentence with a next step, not raw
    # provider text.
    assert result.error is not None
    assert "Settings" in result.error


def test_chat_session_crud_and_deterministic_titles() -> None:
    database = Database(":memory:")
    session = database.create_chat_session()
    title = derive_chat_title(
        "  Help me plan a calm and focused Saturday morning without rushing  "
    )
    renamed = database.rename_chat_session(session.id, title)
    database.add_chat_message(session.id, "user", "Hello")

    assert renamed.title == title
    assert len(title) <= 49
    assert database.list_chat_sessions()[0].id == session.id
    assert database.list_chat_messages(session.id)[0].content == "Hello"

    database.delete_chat_session(session.id)
    assert database.list_chat_sessions() == []
    assert database.connection.execute(
        "SELECT COUNT(*) FROM chat_messages"
    ).fetchone()[0] == 0
    database.close()


def test_archive_restore_and_permanent_delete() -> None:
    database = Database(":memory:")
    habit = database.create_habit("Walk")
    project = database.create_project("Home")
    database.set_habit_archived(habit.id)
    database.set_project_archived(project.id)

    assert [item.id for item in database.list_habits(archived_only=True)] == [
        habit.id
    ]
    assert [item.id for item in database.list_projects(archived_only=True)] == [
        project.id
    ]

    database.set_habit_archived(habit.id, False)
    database.set_project_archived(project.id, False)
    assert database.get_habit(habit.id).archived is False
    assert database.get_project(project.id).archived is False

    database.delete_habit(habit.id)
    database.delete_project(project.id)
    assert database.list_habits(include_archived=True) == []
    assert database.list_projects(include_archived=True) == []
    database.close()


def test_backup_export_restore_and_safety_copy(tmp_path: Path) -> None:
    database_path = tmp_path / "disciple.db"
    database = Database(database_path)
    note = database.create_note("Before", "Keep this.")
    destination = export_backup(database, tmp_path / "backup.json")
    payload = json.loads(destination.read_text(encoding="utf-8"))
    database.update_note(note.id, "After", "Changed.", "")

    safety = restore_backup(database, payload)

    assert database.get_note(note.id).title == "Before"
    assert safety.exists()
    safety_db = Database(safety)
    assert safety_db.get_note(note.id).title == "After"
    safety_db.close()
    database.close()


def test_malformed_backup_rejected_without_modifying_data(tmp_path: Path) -> None:
    database = Database(tmp_path / "disciple.db")
    note = database.create_note("Safe")
    malformed = build_backup(database)
    malformed["data"]["notes"][0].pop("title")

    with pytest.raises(BackupError, match="invalid row"):
        restore_backup(database, malformed)

    assert database.get_note(note.id).title == "Safe"
    assert list(tmp_path.glob("*before-restore*")) == []
    database.close()


def test_schema_two_backup_restores_context_notes_compatibly(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "disciple.db")
    note = database.create_note(
        "Preference",
        "Evening workouts",
        use_as_context=True,
    )
    legacy = build_backup(database)
    legacy["schema_version"] = 2
    for row in legacy["data"]["notes"]:
        row.pop("is_context")
    database.update_note(
        note.id,
        "Changed",
        "Changed",
        "",
        is_context=False,
        use_as_context=False,
    )

    restore_backup(database, legacy)

    restored = database.get_note(note.id)
    assert restored.is_context
    assert restored.use_as_context
    database.close()


def test_provider_settings_environment_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(":memory:")
    save_settings(
        database,
        AppSettings(
            base_url="http://localhost:8080/v1",
            model="local-small",
            timezone="Europe/Vilnius",
            response_length="concise",
        ),
    )
    assert load_settings(database).model == "local-small"
    assert provider_config(database).base_url == "http://localhost:8080/v1"

    monkeypatch.setenv("DISCIPLE_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("DISCIPLE_LLM_MODEL", "environment-model")
    monkeypatch.setenv("DISCIPLE_LLM_API_KEY", "not-persisted")
    effective = provider_config(database)
    assert effective.base_url == "https://example.test/v1"
    assert effective.model == "environment-model"
    assert effective.api_key == "not-persisted"
    assert database.get_setting("api_key") is None
    database.close()


def test_response_length_prompt_behavior() -> None:
    assert "one to three short sentences" in chat_system_prompt("concise")
    assert "only when the question needs it" in chat_system_prompt("normal")
    assert "useful detail" in chat_system_prompt("detailed")
    assert len(chat_system_prompt("normal")) < 1_400
