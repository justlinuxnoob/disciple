"""Understandable versioned JSON backup and safe restore."""

from __future__ import annotations

import json
import sqlite3
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from disciple.db import Database


BACKUP_FORMAT = "disciple-backup"
BACKUP_VERSION = 1

_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "projects": (
        "id", "name", "description", "status", "archived",
        "created_at", "updated_at",
    ),
    "notes": (
        "id", "title", "body", "tags", "created_at", "updated_at",
        "use_as_context", "always_include", "is_context",
    ),
    "project_notes": ("project_id", "note_id"),
    "habits": (
        "id", "name", "recurrence", "weekdays", "start_date", "end_date",
        "non_negotiable", "archived", "created_at", "updated_at",
    ),
    "habit_completions": ("habit_id", "completed_date", "completed_at"),
    "calendar_events": (
        "id", "title", "description", "start_datetime", "end_datetime",
        "all_day", "recurrence", "project_id", "created_at", "updated_at",
    ),
    "chat_sessions": ("id", "title", "created_at", "updated_at"),
    "chat_messages": (
        "id", "session_id", "role", "content", "created_at",
    ),
    "settings": ("key", "value", "updated_at"),
}
_DELETE_ORDER = (
    "chat_messages",
    "habit_completions",
    "project_notes",
    "calendar_events",
    "notes",
    "habits",
    "projects",
    "chat_sessions",
    "settings",
)
_INSERT_ORDER = (
    "projects",
    "notes",
    "project_notes",
    "habits",
    "habit_completions",
    "calendar_events",
    "chat_sessions",
    "chat_messages",
    "settings",
)


class BackupError(RuntimeError):
    """A backup validation or restore error safe to display."""


def current_schema_version(database: Database) -> int:
    row = database.connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
    ).fetchone()
    return int(row[0])


def build_backup(database: Database) -> dict[str, Any]:
    data: dict[str, list[dict[str, Any]]] = {}
    for table, columns in _TABLE_COLUMNS.items():
        rows = database.connection.execute(
            f"SELECT {', '.join(columns)} FROM {table} ORDER BY rowid"
        ).fetchall()
        data[table] = [
            {column: row[column] for column in columns}
            for row in rows
            if table != "settings" or not _looks_secret(str(row["key"]))
        ]
    return {
        "format": BACKUP_FORMAT,
        "version": BACKUP_VERSION,
        "schema_version": current_schema_version(database),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data": data,
    }


def export_backup(database: Database, destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        build_backup(database),
        ensure_ascii=False,
        indent=2,
    )
    path.write_text(payload + "\n", encoding="utf-8")
    return path


def read_backup(source: str | Path) -> dict[str, Any]:
    try:
        payload = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("The selected file is not a readable JSON backup.") from exc
    if not isinstance(payload, dict):
        raise BackupError("The backup root must be a JSON object.")
    return payload


def validate_backup(database: Database, payload: dict[str, Any]) -> None:
    if payload.get("format") != BACKUP_FORMAT:
        raise BackupError("This is not a Disciple backup.")
    if payload.get("version") != BACKUP_VERSION:
        raise BackupError("This backup version is not supported.")
    schema_version = payload.get("schema_version")
    if schema_version not in {2, current_schema_version(database)}:
        raise BackupError("This backup uses an incompatible database schema.")
    data = payload.get("data")
    if not isinstance(data, dict) or set(data) != set(_TABLE_COLUMNS):
        raise BackupError("The backup does not contain the expected data tables.")
    for table, columns in _TABLE_COLUMNS.items():
        expected_columns = columns
        if table == "notes" and schema_version == 2:
            expected_columns = tuple(
                column for column in columns if column != "is_context"
            )
        rows = data[table]
        if not isinstance(rows, list):
            raise BackupError(f"Backup table {table} must be a list.")
        for row in rows:
            if not isinstance(row, dict) or set(row) != set(expected_columns):
                raise BackupError(f"Backup table {table} has an invalid row.")
            if table == "settings" and _looks_secret(str(row["key"])):
                raise BackupError("The backup contains a forbidden secret setting.")

    with tempfile.TemporaryDirectory(prefix="disciple-restore-") as directory:
        staging = Database(Path(directory) / "staging.db")
        try:
            _replace_rows(staging, _normalized_data(payload))
            _exercise_database(staging)
        except (sqlite3.Error, ValueError, TypeError, KeyError) as exc:
            raise BackupError(f"The backup data is invalid: {exc}") from exc
        finally:
            staging.close()


def restore_backup(
    database: Database,
    payload: dict[str, Any],
) -> Path:
    """Validate, create a safety database copy, then restore transactionally."""
    validate_backup(database, payload)
    if str(database.path) == ":memory:":
        raise BackupError("Restore requires Disciple's on-disk database.")
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    safety_path = database.path.with_name(
        f"{database.path.stem}-before-restore-{timestamp}{database.path.suffix}"
    )
    safety_connection = sqlite3.connect(str(safety_path))
    try:
        database.connection.backup(safety_connection)
    except sqlite3.Error as exc:
        raise BackupError(f"Could not create the safety copy: {exc}") from exc
    finally:
        safety_connection.close()
    try:
        _replace_rows(database, _normalized_data(payload))
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise BackupError(
            f"Restore failed; the current data was left unchanged: {exc}"
        ) from exc
    return safety_path


def _replace_rows(
    database: Database,
    data: dict[str, list[dict[str, Any]]],
) -> None:
    connection = database.connection
    try:
        connection.execute("BEGIN IMMEDIATE")
        for table in _DELETE_ORDER:
            connection.execute(f"DELETE FROM {table}")
        for table in _INSERT_ORDER:
            columns = _TABLE_COLUMNS[table]
            placeholders = ", ".join("?" for _ in columns)
            sql = (
                f"INSERT INTO {table} ({', '.join(columns)}) "
                f"VALUES ({placeholders})"
            )
            connection.executemany(
                sql,
                [tuple(row[column] for column in columns) for row in data[table]],
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _normalized_data(
    payload: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """Upgrade the additive 0.4 context field in memory for old backups."""
    data = {
        table: [dict(row) for row in rows]
        for table, rows in payload["data"].items()
    }
    if payload.get("schema_version") == 2:
        for note in data["notes"]:
            note["is_context"] = int(bool(note["use_as_context"]))
    return data


def _looks_secret(key: str) -> bool:
    normalized = key.lower()
    return "api_key" in normalized or "secret" in normalized or "token" in normalized


def _exercise_database(database: Database) -> None:
    """Parse restored domain values so SQLite's permissive typing is not enough."""
    database.list_notes()
    projects = database.list_projects(include_archived=True)
    for project in projects:
        database.list_project_notes(project.id)
    database.list_habits(include_archived=True)
    database.list_events()
    for session in database.list_chat_sessions(limit=1_000_000):
        database.list_chat_messages(session.id)
    completions = database.connection.execute(
        "SELECT completed_date FROM habit_completions"
    ).fetchall()
    for row in completions:
        date.fromisoformat(row["completed_date"])
