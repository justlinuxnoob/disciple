from __future__ import annotations

from pathlib import Path

from disciple.db import Database


EXPECTED_TABLES = {
    "calendar_events",
    "chat_messages",
    "chat_sessions",
    "habit_completions",
    "habits",
    "notes",
    "notes_fts",
    "project_notes",
    "projects",
    "schema_migrations",
    "settings",
}


def test_database_initialization_applies_initial_migration(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "disciple.db"
    database = Database(path)
    tables = {
        row[0]
        for row in database.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    migrations = database.connection.execute(
        "SELECT version, name FROM schema_migrations ORDER BY version"
    ).fetchall()

    assert path.exists()
    assert EXPECTED_TABLES <= tables
    assert [(row["version"], row["name"]) for row in migrations] == [
        (1, "001_initial.sql"),
        (2, "002_personal_context.sql"),
        (3, "003_assistant_context_state.sql"),
    ]
    database.close()


def test_migration_is_idempotent_when_database_reopens(tmp_path: Path) -> None:
    path = tmp_path / "disciple.db"
    first = Database(path)
    note = first.create_note("Kept", "User data survives startup.")
    first.close()

    second = Database(path)
    migration_count = second.connection.execute(
        "SELECT COUNT(*) FROM schema_migrations"
    ).fetchone()[0]

    assert migration_count == 3
    assert second.get_note(note.id).body == "User data survives startup."
    assert not second.get_note(note.id).use_as_context
    assert not second.get_note(note.id).is_context
    second.close()


def test_foreign_keys_are_enabled() -> None:
    database = Database(":memory:")
    enabled = database.connection.execute("PRAGMA foreign_keys").fetchone()[0]
    assert enabled == 1
    database.close()
