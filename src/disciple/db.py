"""SQLite persistence and compact repository methods."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from importlib import resources
from pathlib import Path

from disciple.habits import DAILY, VALID_RECURRENCES, is_habit_due, normalize_weekdays


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_database_path() -> Path:
    """Return the conventional per-user data path without creating it."""
    from os import environ

    data_home = environ.get("XDG_DATA_HOME")
    root = Path(data_home).expanduser() if data_home else Path.home() / ".local/share"
    return root / "disciple" / "disciple.db"


@dataclass(frozen=True, slots=True)
class Note:
    id: int
    title: str
    body: str
    tags: str
    project_id: int | None
    project_name: str | None
    is_context: bool
    use_as_context: bool
    always_include: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class Habit:
    id: int
    name: str
    recurrence: str
    weekdays: tuple[int, ...]
    start_date: date | None
    end_date: date | None
    non_negotiable: bool
    archived: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class DueHabit:
    habit: Habit
    completed: bool


@dataclass(frozen=True, slots=True)
class Project:
    id: int
    name: str
    description: str
    status: str
    archived: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    id: int
    title: str
    description: str
    start_datetime: datetime
    end_datetime: datetime
    all_day: bool
    recurrence: str | None
    project_id: int | None
    project_name: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class CalendarEventDraft:
    title: str
    start_datetime: datetime
    end_datetime: datetime
    description: str = ""
    all_day: bool = False
    recurrence: str | None = None
    project_id: int | None = None


@dataclass(frozen=True, slots=True)
class CalendarBatchResult:
    events: tuple[CalendarEvent, ...]
    created_ids: tuple[int, ...]

    @property
    def changed(self) -> bool:
        return bool(self.created_ids)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    id: int
    session_id: int
    role: str
    content: str
    created_at: str


@dataclass(frozen=True, slots=True)
class ChatSession:
    id: int
    title: str
    created_at: str
    updated_at: str


def _parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _note_from_row(row: sqlite3.Row) -> Note:
    keys = row.keys()
    return Note(
        id=row["id"],
        title=row["title"],
        body=row["body"],
        tags=row["tags"],
        project_id=row["project_id"] if "project_id" in keys else None,
        project_name=row["project_name"] if "project_name" in keys else None,
        is_context=bool(row["is_context"]),
        use_as_context=bool(row["use_as_context"]),
        always_include=bool(row["always_include"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _habit_from_row(row: sqlite3.Row) -> Habit:
    weekdays = tuple(int(value) for value in row["weekdays"].split(",") if value)
    return Habit(
        id=row["id"],
        name=row["name"],
        recurrence=row["recurrence"],
        weekdays=weekdays,
        start_date=_parse_date(row["start_date"]),
        end_date=_parse_date(row["end_date"]),
        non_negotiable=bool(row["non_negotiable"]),
        archived=bool(row["archived"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _project_from_row(row: sqlite3.Row) -> Project:
    return Project(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        status=row["status"],
        archived=bool(row["archived"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _event_from_row(row: sqlite3.Row) -> CalendarEvent:
    keys = row.keys()
    return CalendarEvent(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        start_datetime=datetime.fromisoformat(row["start_datetime"]),
        end_datetime=datetime.fromisoformat(row["end_datetime"]),
        all_day=bool(row["all_day"]),
        recurrence=row["recurrence"],
        project_id=row["project_id"],
        project_name=row["project_name"] if "project_name" in keys else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


_UNSET = object()
_NOTE_SELECT = """
    SELECT notes.*, project_notes.project_id, projects.name AS project_name
    FROM notes
    LEFT JOIN project_notes ON project_notes.note_id = notes.id
    LEFT JOIN projects ON projects.id = project_notes.project_id
"""
_PROJECT_STATUSES = {"active", "paused", "completed"}


class Database:
    """Own one application connection and its repository operations."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else default_database_path()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.path))
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA busy_timeout = 5000")
        if str(self.path) != ":memory:":
            self.connection.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    def close(self) -> None:
        self.connection.close()

    def migrate(self) -> None:
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        self.connection.commit()
        applied = {
            row[0]
            for row in self.connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        }
        migration_root = resources.files("disciple.migrations")
        for item in sorted(migration_root.iterdir(), key=lambda entry: entry.name):
            match = re.fullmatch(r"(\d+)_.*\.sql", item.name)
            if match is None:
                continue
            version = int(match.group(1))
            if version in applied:
                continue
            script = item.read_text(encoding="utf-8")
            name = item.name.replace("'", "''")
            applied_at = _utc_now().replace("'", "''")
            try:
                self.connection.executescript(
                    "BEGIN IMMEDIATE;\n"
                    f"{script}\n"
                    "INSERT INTO schema_migrations(version, name, applied_at) "
                    f"VALUES ({version}, '{name}', '{applied_at}');\n"
                    "COMMIT;"
                )
            except Exception:
                if self.connection.in_transaction:
                    self.connection.rollback()
                raise

    # Notes

    def create_note(
        self,
        title: str,
        body: str = "",
        tags: str = "",
        *,
        project_id: int | None = None,
        is_context: bool = False,
        use_as_context: bool = False,
        always_include: bool = False,
    ) -> Note:
        if use_as_context:
            is_context = True
        if always_include and not use_as_context:
            raise ValueError("Always-included notes must be enabled as context.")
        if project_id is not None:
            self.get_project(project_id)
        now = _utc_now()
        clean_title = title.strip() or "Untitled"
        cursor = self.connection.execute(
            """
            INSERT INTO notes(
                title, body, tags, is_context, use_as_context, always_include,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_title,
                body,
                tags.strip(),
                int(is_context),
                int(use_as_context),
                int(always_include),
                now,
                now,
            ),
        )
        if project_id is not None:
            self.connection.execute(
                "INSERT INTO project_notes(project_id, note_id) VALUES (?, ?)",
                (project_id, cursor.lastrowid),
            )
        self.connection.commit()
        return self.get_note(cursor.lastrowid)

    def get_note(self, note_id: int) -> Note:
        row = self.connection.execute(
            f"{_NOTE_SELECT} WHERE notes.id = ?", (note_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Note {note_id} does not exist.")
        return _note_from_row(row)

    def update_note(
        self,
        note_id: int,
        title: str,
        body: str,
        tags: str,
        *,
        project_id: int | None | object = _UNSET,
        is_context: bool | None = None,
        use_as_context: bool | None = None,
        always_include: bool | None = None,
    ) -> Note:
        existing = self.get_note(note_id)
        selected_project = (
            existing.project_id if project_id is _UNSET else project_id
        )
        if selected_project is not None:
            if not isinstance(selected_project, int) or isinstance(
                selected_project, bool
            ):
                raise ValueError("Project ID must be an integer or null.")
            self.get_project(selected_project)
        selected_context = (
            existing.use_as_context if use_as_context is None else use_as_context
        )
        selected_is_context = (
            existing.is_context if is_context is None else is_context
        )
        if selected_context:
            selected_is_context = True
        selected_always = (
            existing.always_include if always_include is None else always_include
        )
        if selected_always and not selected_context:
            raise ValueError("Always-included notes must be enabled as context.")
        if not selected_is_context and (selected_context or selected_always):
            raise ValueError("Normal notes cannot be enabled as assistant context.")
        clean_title = title.strip() or "Untitled"
        cursor = self.connection.execute(
            """
            UPDATE notes
            SET title = ?, body = ?, tags = ?, is_context = ?,
                use_as_context = ?, always_include = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                clean_title,
                body,
                tags.strip(),
                int(selected_is_context),
                int(selected_context),
                int(selected_always),
                _utc_now(),
                note_id,
            ),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Note {note_id} does not exist.")
        if project_id is not _UNSET:
            self.connection.execute(
                "DELETE FROM project_notes WHERE note_id = ?", (note_id,)
            )
            if selected_project is not None:
                self.connection.execute(
                    "INSERT INTO project_notes(project_id, note_id) VALUES (?, ?)",
                    (selected_project, note_id),
                )
        self.connection.commit()
        return self.get_note(note_id)

    def delete_note(self, note_id: int) -> None:
        cursor = self.connection.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        if cursor.rowcount == 0:
            raise KeyError(f"Note {note_id} does not exist.")
        self.connection.commit()

    def list_notes(
        self,
        search: str = "",
        *,
        context_only: bool = False,
        normal_only: bool = False,
    ) -> list[Note]:
        if context_only and normal_only:
            raise ValueError("A note list cannot be both context-only and normal-only.")
        tokens = re.findall(r"[^\W_]+", search, flags=re.UNICODE)
        context_sql = (
            " WHERE notes.is_context = 1"
            if context_only
            else " WHERE notes.is_context = 0"
            if normal_only
            else ""
        )
        if not tokens:
            rows = self.connection.execute(
                f"{_NOTE_SELECT}{context_sql} "
                "ORDER BY notes.updated_at DESC, notes.id DESC"
            ).fetchall()
        else:
            query = " AND ".join(f'"{token.replace(chr(34), chr(34) * 2)}"*' for token in tokens)
            rows = self.connection.execute(
                f"""
                SELECT notes.*
                    , project_notes.project_id
                    , projects.name AS project_name
                FROM notes_fts
                JOIN notes ON notes.id = notes_fts.rowid
                LEFT JOIN project_notes ON project_notes.note_id = notes.id
                LEFT JOIN projects ON projects.id = project_notes.project_id
                WHERE notes_fts MATCH ?
                  AND (? = 0 OR notes.is_context = 1)
                  AND (? = 0 OR notes.is_context = 0)
                ORDER BY bm25(notes_fts), notes.updated_at DESC
                """,
                (query, int(context_only), int(normal_only)),
            ).fetchall()
        return [_note_from_row(row) for row in rows]

    def restore_note(self, note: Note) -> Note:
        """Restore the exact persisted fields captured before a reversible edit."""
        self.get_note(note.id)
        if note.project_id is not None:
            self.get_project(note.project_id)
        self.connection.execute(
            """
            UPDATE notes
            SET title = ?, body = ?, tags = ?, is_context = ?,
                use_as_context = ?, always_include = ?,
                created_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                note.title,
                note.body,
                note.tags,
                int(note.is_context),
                int(note.use_as_context),
                int(note.always_include),
                note.created_at,
                note.updated_at,
                note.id,
            ),
        )
        self.connection.execute(
            "DELETE FROM project_notes WHERE note_id = ?", (note.id,)
        )
        if note.project_id is not None:
            self.connection.execute(
                "INSERT INTO project_notes(project_id, note_id) VALUES (?, ?)",
                (note.project_id, note.id),
            )
        self.connection.commit()
        return self.get_note(note.id)

    def list_always_context_notes(self, limit: int = 5) -> list[Note]:
        rows = self.connection.execute(
            f"""
            {_NOTE_SELECT}
            WHERE notes.use_as_context = 1 AND notes.always_include = 1
            ORDER BY notes.updated_at DESC, notes.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [_note_from_row(row) for row in rows]

    def search_context_notes(
        self,
        search: str,
        *,
        limit: int = 3,
        exclude_ids: tuple[int, ...] = (),
    ) -> list[Note]:
        """Retrieve relevant context notes, excluding ones already included.

        Always-included notes stay eligible here so that a saved memory beyond
        the always-include cap can still be found by relevance instead of
        becoming unreachable.
        """
        stopwords = {
            "a", "an", "and", "are", "at", "be", "do", "for", "i", "in",
            "is", "it", "me", "my", "of", "on", "or", "the", "to", "what",
        }
        tokens = [
            token
            for token in re.findall(r"[^\W_]+", search.lower(), flags=re.UNICODE)
            if token not in stopwords and len(token) > 1
        ][:20]
        if not tokens:
            return []
        query = " OR ".join(f'"{token}"*' for token in dict.fromkeys(tokens))
        exclusions = ""
        params: list[object] = [query]
        if exclude_ids:
            placeholders = ",".join("?" for _ in exclude_ids)
            exclusions = f" AND notes.id NOT IN ({placeholders})"
            params.extend(exclude_ids)
        params.append(limit)
        rows = self.connection.execute(
            f"""
            SELECT notes.*, project_notes.project_id,
                   projects.name AS project_name
            FROM notes_fts
            JOIN notes ON notes.id = notes_fts.rowid
            LEFT JOIN project_notes ON project_notes.note_id = notes.id
            LEFT JOIN projects ON projects.id = project_notes.project_id
            WHERE notes_fts MATCH ?
              AND notes.use_as_context = 1
              {exclusions}
            ORDER BY bm25(notes_fts), notes.updated_at DESC, notes.id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
        return [_note_from_row(row) for row in rows]

    # Habits

    def create_habit(
        self,
        name: str,
        *,
        recurrence: str = DAILY,
        weekdays: tuple[int, ...] = (),
        start_date: date | None = None,
        end_date: date | None = None,
        non_negotiable: bool = False,
    ) -> Habit:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Habit name is required.")
        if recurrence not in VALID_RECURRENCES:
            raise ValueError("Recurrence must be daily or weekdays.")
        clean_weekdays = normalize_weekdays(weekdays)
        if recurrence == "weekdays" and not clean_weekdays:
            raise ValueError("Select at least one weekday.")
        if start_date and end_date and end_date < start_date:
            raise ValueError("End date cannot be before start date.")
        now = _utc_now()
        cursor = self.connection.execute(
            """
            INSERT INTO habits(
                name, recurrence, weekdays, start_date, end_date,
                non_negotiable, archived, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                clean_name,
                recurrence,
                ",".join(str(day) for day in clean_weekdays),
                start_date.isoformat() if start_date else None,
                end_date.isoformat() if end_date else None,
                int(non_negotiable),
                now,
                now,
            ),
        )
        self.connection.commit()
        return self.get_habit(cursor.lastrowid)

    def get_habit(self, habit_id: int) -> Habit:
        row = self.connection.execute(
            "SELECT * FROM habits WHERE id = ?", (habit_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Habit {habit_id} does not exist.")
        return _habit_from_row(row)

    def update_habit(
        self,
        habit_id: int,
        name: str,
        *,
        recurrence: str,
        weekdays: tuple[int, ...] = (),
        start_date: date | None = None,
        end_date: date | None = None,
        non_negotiable: bool = False,
    ) -> Habit:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Habit name is required.")
        if recurrence not in VALID_RECURRENCES:
            raise ValueError("Recurrence must be daily or weekdays.")
        clean_weekdays = normalize_weekdays(weekdays)
        if recurrence == "weekdays" and not clean_weekdays:
            raise ValueError("Select at least one weekday.")
        if start_date and end_date and end_date < start_date:
            raise ValueError("End date cannot be before start date.")
        cursor = self.connection.execute(
            """
            UPDATE habits
            SET name = ?, recurrence = ?, weekdays = ?, start_date = ?,
                end_date = ?, non_negotiable = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                clean_name,
                recurrence,
                ",".join(str(day) for day in clean_weekdays),
                start_date.isoformat() if start_date else None,
                end_date.isoformat() if end_date else None,
                int(non_negotiable),
                _utc_now(),
                habit_id,
            ),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Habit {habit_id} does not exist.")
        self.connection.commit()
        return self.get_habit(habit_id)

    def list_habits(
        self,
        *,
        include_archived: bool = False,
        archived_only: bool = False,
    ) -> list[Habit]:
        sql = "SELECT * FROM habits"
        params: tuple[object, ...] = ()
        if archived_only:
            sql += " WHERE archived = ?"
            params = (1,)
        elif not include_archived:
            sql += " WHERE archived = ?"
            params = (0,)
        sql += " ORDER BY non_negotiable DESC, name COLLATE NOCASE"
        rows = self.connection.execute(sql, params).fetchall()
        return [_habit_from_row(row) for row in rows]

    def set_habit_archived(self, habit_id: int, archived: bool = True) -> None:
        cursor = self.connection.execute(
            "UPDATE habits SET archived = ?, updated_at = ? WHERE id = ?",
            (int(archived), _utc_now(), habit_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Habit {habit_id} does not exist.")
        self.connection.commit()

    def restore_habit(self, habit: Habit) -> Habit:
        """Restore the exact persisted fields captured before a reversible edit."""
        self.get_habit(habit.id)
        self.connection.execute(
            """
            UPDATE habits
            SET name = ?, recurrence = ?, weekdays = ?, start_date = ?,
                end_date = ?, non_negotiable = ?, archived = ?,
                created_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                habit.name,
                habit.recurrence,
                ",".join(str(day) for day in habit.weekdays),
                habit.start_date.isoformat() if habit.start_date else None,
                habit.end_date.isoformat() if habit.end_date else None,
                int(habit.non_negotiable),
                int(habit.archived),
                habit.created_at,
                habit.updated_at,
                habit.id,
            ),
        )
        self.connection.commit()
        return self.get_habit(habit.id)

    def delete_habit(self, habit_id: int) -> None:
        cursor = self.connection.execute(
            "DELETE FROM habits WHERE id = ?", (habit_id,)
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Habit {habit_id} does not exist.")
        self.connection.commit()

    def is_habit_complete(self, habit_id: int, on_date: date) -> bool:
        row = self.connection.execute(
            """
            SELECT 1 FROM habit_completions
            WHERE habit_id = ? AND completed_date = ?
            """,
            (habit_id, on_date.isoformat()),
        ).fetchone()
        return row is not None

    def habit_completion_timestamp(
        self, habit_id: int, on_date: date
    ) -> str | None:
        row = self.connection.execute(
            """
            SELECT completed_at FROM habit_completions
            WHERE habit_id = ? AND completed_date = ?
            """,
            (habit_id, on_date.isoformat()),
        ).fetchone()
        return str(row["completed_at"]) if row is not None else None

    def set_habit_complete(
        self, habit_id: int, on_date: date, completed: bool
    ) -> None:
        self.get_habit(habit_id)
        if completed:
            self.connection.execute(
                """
                INSERT INTO habit_completions(habit_id, completed_date, completed_at)
                VALUES (?, ?, ?)
                ON CONFLICT(habit_id, completed_date) DO NOTHING
                """,
                (habit_id, on_date.isoformat(), _utc_now()),
            )
        else:
            self.connection.execute(
                """
                DELETE FROM habit_completions
                WHERE habit_id = ? AND completed_date = ?
                """,
                (habit_id, on_date.isoformat()),
            )
        self.connection.commit()

    def restore_habit_completion(
        self,
        habit_id: int,
        on_date: date,
        completed_at: str | None,
    ) -> None:
        self.get_habit(habit_id)
        self.connection.execute(
            """
            DELETE FROM habit_completions
            WHERE habit_id = ? AND completed_date = ?
            """,
            (habit_id, on_date.isoformat()),
        )
        if completed_at is not None:
            self.connection.execute(
                """
                INSERT INTO habit_completions(
                    habit_id, completed_date, completed_at
                ) VALUES (?, ?, ?)
                """,
                (habit_id, on_date.isoformat(), completed_at),
            )
        self.connection.commit()

    def due_habits(self, on_date: date) -> list[DueHabit]:
        due: list[DueHabit] = []
        for habit in self.list_habits():
            if is_habit_due(
                on_date,
                recurrence=habit.recurrence,
                weekdays=habit.weekdays,
                start_date=habit.start_date,
                end_date=habit.end_date,
            ):
                due.append(
                    DueHabit(
                        habit=habit,
                        completed=self.is_habit_complete(habit.id, on_date),
                    )
                )
        return due

    # Projects

    def create_project(
        self,
        name: str,
        description: str = "",
        *,
        status: str = "active",
    ) -> Project:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Project name is required.")
        if status not in _PROJECT_STATUSES:
            raise ValueError("Project status must be active, paused, or completed.")
        now = _utc_now()
        cursor = self.connection.execute(
            """
            INSERT INTO projects(
                name, description, status, archived, created_at, updated_at
            )
            VALUES (?, ?, ?, 0, ?, ?)
            """,
            (clean_name, description.strip(), status, now, now),
        )
        self.connection.commit()
        return self.get_project(cursor.lastrowid)

    def get_project(self, project_id: int) -> Project:
        row = self.connection.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Project {project_id} does not exist.")
        return _project_from_row(row)

    def update_project(
        self,
        project_id: int,
        name: str,
        description: str,
        *,
        status: str,
    ) -> Project:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Project name is required.")
        if status not in _PROJECT_STATUSES:
            raise ValueError("Project status must be active, paused, or completed.")
        cursor = self.connection.execute(
            """
            UPDATE projects
            SET name = ?, description = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (clean_name, description.strip(), status, _utc_now(), project_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Project {project_id} does not exist.")
        self.connection.commit()
        return self.get_project(project_id)

    def list_projects(
        self,
        *,
        status: str | None = None,
        include_archived: bool = False,
        archived_only: bool = False,
    ) -> list[Project]:
        if status is not None and status not in _PROJECT_STATUSES:
            raise ValueError("Project status must be active, paused, or completed.")
        conditions: list[str] = []
        params: list[object] = []
        if archived_only:
            conditions.append("archived = ?")
            params.append(1)
        elif not include_archived:
            conditions.append("archived = ?")
            params.append(0)
        if status is not None:
            conditions.append("status = ?")
            params.append(status)
        sql = "SELECT * FROM projects"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += (
            " ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 "
            "ELSE 2 END, name COLLATE NOCASE"
        )
        rows = self.connection.execute(sql, tuple(params)).fetchall()
        return [_project_from_row(row) for row in rows]

    def set_project_archived(
        self, project_id: int, archived: bool = True
    ) -> None:
        cursor = self.connection.execute(
            "UPDATE projects SET archived = ?, updated_at = ? WHERE id = ?",
            (int(archived), _utc_now(), project_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Project {project_id} does not exist.")
        self.connection.commit()

    def restore_project(self, project: Project) -> Project:
        """Restore the exact persisted fields captured before a reversible edit."""
        self.get_project(project.id)
        self.connection.execute(
            """
            UPDATE projects
            SET name = ?, description = ?, status = ?, archived = ?,
                created_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                project.name,
                project.description,
                project.status,
                int(project.archived),
                project.created_at,
                project.updated_at,
                project.id,
            ),
        )
        self.connection.commit()
        return self.get_project(project.id)

    def delete_project(self, project_id: int) -> None:
        cursor = self.connection.execute(
            "DELETE FROM projects WHERE id = ?", (project_id,)
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Project {project_id} does not exist.")
        self.connection.commit()

    def list_project_notes(self, project_id: int) -> list[Note]:
        self.get_project(project_id)
        rows = self.connection.execute(
            f"""
            {_NOTE_SELECT}
            WHERE project_notes.project_id = ?
            ORDER BY notes.updated_at DESC, notes.id DESC
            """,
            (project_id,),
        ).fetchall()
        return [_note_from_row(row) for row in rows]

    # Calendar

    @staticmethod
    def _validate_event_range(
        start_datetime: datetime, end_datetime: datetime
    ) -> None:
        if start_datetime.tzinfo is None or end_datetime.tzinfo is None:
            raise ValueError("Calendar event datetimes must include a timezone.")
        if end_datetime <= start_datetime:
            raise ValueError("Event end must be after its start.")

    def create_event(
        self,
        title: str,
        start_datetime: datetime,
        end_datetime: datetime,
        *,
        description: str = "",
        all_day: bool = False,
        recurrence: str | None = None,
        project_id: int | None = None,
    ) -> CalendarEvent:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Event title is required.")
        self._validate_event_range(start_datetime, end_datetime)
        if project_id is not None:
            self.get_project(project_id)
        now = _utc_now()
        cursor = self.connection.execute(
            """
            INSERT INTO calendar_events(
                title, description, start_datetime, end_datetime, all_day,
                recurrence, project_id, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_title,
                description.strip(),
                start_datetime.isoformat(timespec="minutes"),
                end_datetime.isoformat(timespec="minutes"),
                int(all_day),
                recurrence,
                project_id,
                now,
                now,
            ),
        )
        self.connection.commit()
        return self.get_event(cursor.lastrowid)

    def create_event_batch(
        self, drafts: list[CalendarEventDraft]
    ) -> CalendarBatchResult:
        """Validate and insert at most 14 events in one all-or-nothing write.

        An exact repeat returns the already persisted batch. A partial overlap
        is rejected so a caller cannot accidentally produce a mixed schedule.
        """
        if not drafts:
            raise ValueError("A calendar batch requires at least one event.")
        if len(drafts) > 14:
            raise ValueError("A calendar batch can contain at most 14 events.")

        normalized: list[CalendarEventDraft] = []
        keys: set[tuple[object, ...]] = set()
        for draft in drafts:
            clean_title = draft.title.strip()
            if not clean_title:
                raise ValueError("Event title is required.")
            self._validate_event_range(
                draft.start_datetime, draft.end_datetime
            )
            if draft.project_id is not None:
                self.get_project(draft.project_id)
            item = CalendarEventDraft(
                title=clean_title,
                start_datetime=draft.start_datetime,
                end_datetime=draft.end_datetime,
                description=draft.description.strip(),
                all_day=bool(draft.all_day),
                recurrence=draft.recurrence,
                project_id=draft.project_id,
            )
            key = self._event_draft_key(item)
            if key in keys:
                raise ValueError("A calendar batch contains duplicate events.")
            keys.add(key)
            normalized.append(item)

        created_ids: list[int] = []
        matched_ids: list[int] = []
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            for draft in normalized:
                duplicate = self.connection.execute(
                    """
                    SELECT id FROM calendar_events
                    WHERE title = ?
                      AND start_datetime = ?
                      AND end_datetime = ?
                      AND all_day = ?
                      AND COALESCE(project_id, -1) = COALESCE(?, -1)
                    ORDER BY id
                    LIMIT 1
                    """,
                    (
                        draft.title,
                        draft.start_datetime.isoformat(timespec="minutes"),
                        draft.end_datetime.isoformat(timespec="minutes"),
                        int(draft.all_day),
                        draft.project_id,
                    ),
                ).fetchone()
                if duplicate is not None:
                    matched_ids.append(int(duplicate["id"]))

            if matched_ids and len(matched_ids) != len(normalized):
                raise ValueError(
                    "Part of this schedule already exists; no events were added."
                )
            if not matched_ids:
                now = _utc_now()
                for draft in normalized:
                    cursor = self.connection.execute(
                        """
                        INSERT INTO calendar_events(
                            title, description, start_datetime, end_datetime,
                            all_day, recurrence, project_id, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            draft.title,
                            draft.description,
                            draft.start_datetime.isoformat(timespec="minutes"),
                            draft.end_datetime.isoformat(timespec="minutes"),
                            int(draft.all_day),
                            draft.recurrence,
                            draft.project_id,
                            now,
                            now,
                        ),
                    )
                    created_ids.append(int(cursor.lastrowid))
            self.connection.commit()
        except Exception:
            if self.connection.in_transaction:
                self.connection.rollback()
            raise

        event_ids = matched_ids or created_ids
        return CalendarBatchResult(
            events=tuple(self.get_event(event_id) for event_id in event_ids),
            created_ids=tuple(created_ids),
        )

    def delete_events(self, event_ids: tuple[int, ...]) -> None:
        """Delete an exact event group transactionally for grouped Undo."""
        unique_ids = tuple(dict.fromkeys(int(value) for value in event_ids))
        if not unique_ids:
            raise ValueError("No calendar events were selected.")
        placeholders = ",".join("?" for _ in unique_ids)
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            found = self.connection.execute(
                f"SELECT COUNT(*) AS count FROM calendar_events "
                f"WHERE id IN ({placeholders})",
                unique_ids,
            ).fetchone()
            if found is None or int(found["count"]) != len(unique_ids):
                raise KeyError("One or more calendar events no longer exist.")
            self.connection.execute(
                f"DELETE FROM calendar_events WHERE id IN ({placeholders})",
                unique_ids,
            )
            self.connection.commit()
        except Exception:
            if self.connection.in_transaction:
                self.connection.rollback()
            raise

    @staticmethod
    def _event_draft_key(draft: CalendarEventDraft) -> tuple[object, ...]:
        return (
            draft.title,
            draft.start_datetime.isoformat(timespec="minutes"),
            draft.end_datetime.isoformat(timespec="minutes"),
            draft.all_day,
            draft.project_id,
        )

    def get_event(self, event_id: int) -> CalendarEvent:
        row = self.connection.execute(
            """
            SELECT calendar_events.*, projects.name AS project_name
            FROM calendar_events
            LEFT JOIN projects ON projects.id = calendar_events.project_id
            WHERE calendar_events.id = ?
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Event {event_id} does not exist.")
        return _event_from_row(row)

    def update_event(
        self,
        event_id: int,
        title: str,
        start_datetime: datetime,
        end_datetime: datetime,
        *,
        description: str = "",
        all_day: bool = False,
        recurrence: str | None = None,
        project_id: int | None = None,
    ) -> CalendarEvent:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Event title is required.")
        self._validate_event_range(start_datetime, end_datetime)
        if project_id is not None:
            self.get_project(project_id)
        cursor = self.connection.execute(
            """
            UPDATE calendar_events
            SET title = ?, description = ?, start_datetime = ?,
                end_datetime = ?, all_day = ?, recurrence = ?,
                project_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                clean_title,
                description.strip(),
                start_datetime.isoformat(timespec="minutes"),
                end_datetime.isoformat(timespec="minutes"),
                int(all_day),
                recurrence,
                project_id,
                _utc_now(),
                event_id,
            ),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Event {event_id} does not exist.")
        self.connection.commit()
        return self.get_event(event_id)

    def delete_event(self, event_id: int) -> None:
        cursor = self.connection.execute(
            "DELETE FROM calendar_events WHERE id = ?", (event_id,)
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Event {event_id} does not exist.")
        self.connection.commit()

    def restore_event(self, event: CalendarEvent) -> CalendarEvent:
        """Restore the exact persisted fields captured before a reversible edit."""
        self.get_event(event.id)
        if event.project_id is not None:
            self.get_project(event.project_id)
        self.connection.execute(
            """
            UPDATE calendar_events
            SET title = ?, description = ?, start_datetime = ?,
                end_datetime = ?, all_day = ?, recurrence = ?,
                project_id = ?, created_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                event.title,
                event.description,
                event.start_datetime.isoformat(timespec="minutes"),
                event.end_datetime.isoformat(timespec="minutes"),
                int(event.all_day),
                event.recurrence,
                event.project_id,
                event.created_at,
                event.updated_at,
                event.id,
            ),
        )
        self.connection.commit()
        return self.get_event(event.id)

    def list_events(
        self,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
    ) -> list[CalendarEvent]:
        conditions: list[str] = []
        params: list[object] = []
        if start is not None:
            conditions.append("julianday(calendar_events.end_datetime) > julianday(?)")
            params.append(start.isoformat(timespec="minutes"))
        if end is not None:
            conditions.append(
                "julianday(calendar_events.start_datetime) < julianday(?)"
            )
            params.append(end.isoformat(timespec="minutes"))
        sql = """
            SELECT calendar_events.*, projects.name AS project_name
            FROM calendar_events
            LEFT JOIN projects ON projects.id = calendar_events.project_id
        """
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY calendar_events.start_datetime, calendar_events.id"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        rows = self.connection.execute(sql, tuple(params)).fetchall()
        return [_event_from_row(row) for row in rows]

    def events_for_date(
        self, on_date: date, timezone_info: tzinfo
    ) -> list[CalendarEvent]:
        day_start = datetime.combine(on_date, datetime.min.time(), timezone_info)
        day_end = datetime.combine(
            on_date + timedelta(days=1),
            datetime.min.time(),
            timezone_info,
        )
        return self.list_events(start=day_start, end=day_end)

    # Chat

    def create_chat_session(self, title: str = "New chat") -> ChatSession:
        clean_title = title.strip() or "New chat"
        now = _utc_now()
        cursor = self.connection.execute(
            """
            INSERT INTO chat_sessions(title, created_at, updated_at)
            VALUES (?, ?, ?)
            """,
            (clean_title, now, now),
        )
        self.connection.commit()
        return self.get_chat_session(int(cursor.lastrowid))

    def get_chat_session(self, session_id: int) -> ChatSession:
        row = self.connection.execute(
            "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Chat session {session_id} does not exist.")
        return ChatSession(
            id=row["id"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_chat_sessions(self, *, limit: int = 30) -> list[ChatSession]:
        if limit <= 0:
            return []
        rows = self.connection.execute(
            """
            SELECT * FROM chat_sessions
            ORDER BY updated_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            ChatSession(
                id=row["id"],
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def rename_chat_session(self, session_id: int, title: str) -> ChatSession:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Chat title is required.")
        cursor = self.connection.execute(
            """
            UPDATE chat_sessions
            SET title = ?, updated_at = ?
            WHERE id = ?
            """,
            (clean_title, _utc_now(), session_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Chat session {session_id} does not exist.")
        self.connection.commit()
        return self.get_chat_session(session_id)

    def delete_chat_session(self, session_id: int) -> None:
        cursor = self.connection.execute(
            "DELETE FROM chat_sessions WHERE id = ?", (session_id,)
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Chat session {session_id} does not exist.")
        self.connection.commit()

    def default_chat_session(self) -> int:
        row = self.connection.execute(
            "SELECT id FROM chat_sessions ORDER BY updated_at DESC, id DESC LIMIT 1"
        ).fetchone()
        if row is not None:
            return row["id"]
        return self.create_chat_session().id

    def add_chat_message(self, session_id: int, role: str, content: str) -> ChatMessage:
        if role not in {"user", "assistant", "system"}:
            raise ValueError("Invalid chat role.")
        self.get_chat_session(session_id)
        now = _utc_now()
        cursor = self.connection.execute(
            """
            INSERT INTO chat_messages(session_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, role, content, now),
        )
        self.connection.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (now, session_id),
        )
        self.connection.commit()
        return ChatMessage(
            id=int(cursor.lastrowid),
            session_id=session_id,
            role=role,
            content=content,
            created_at=now,
        )

    def update_chat_message(self, message_id: int, content: str) -> ChatMessage:
        now = _utc_now()
        cursor = self.connection.execute(
            "UPDATE chat_messages SET content = ? WHERE id = ?",
            (content, message_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"Chat message {message_id} does not exist.")
        row = self.connection.execute(
            "SELECT * FROM chat_messages WHERE id = ?", (message_id,)
        ).fetchone()
        self.connection.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (now, row["session_id"]),
        )
        self.connection.commit()
        return ChatMessage(
            id=row["id"],
            session_id=row["session_id"],
            role=row["role"],
            content=content,
            created_at=row["created_at"],
        )

    def list_chat_messages(
        self, session_id: int, *, limit: int | None = None
    ) -> list[ChatMessage]:
        if limit is None:
            rows = self.connection.execute(
                """
                SELECT * FROM chat_messages
                WHERE session_id = ?
                ORDER BY id
                """,
                (session_id,),
            ).fetchall()
        else:
            rows = self.connection.execute(
                """
                SELECT * FROM (
                    SELECT * FROM chat_messages
                    WHERE session_id = ?
                    ORDER BY id DESC LIMIT ?
                ) ORDER BY id
                """,
                (session_id, limit),
            ).fetchall()
        return [
            ChatMessage(
                id=row["id"],
                session_id=row["session_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    # Settings

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.connection.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        clean_key = key.strip()
        if not clean_key:
            raise ValueError("Setting key is required.")
        self.connection.execute(
            """
            INSERT INTO settings(key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE
            SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (clean_key, value, _utc_now()),
        )
        self.connection.commit()
