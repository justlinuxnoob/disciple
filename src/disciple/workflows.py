"""A few bounded local workflows for ordinary compound and follow-up requests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from disciple.action_types import ActionCall, ActionResult
from disciple.control import (
    ControlActionService,
    ControlResult,
    control_result_from_action_result,
    validate_action_call,
)
from disciple.db import Database, Note, Project
from disciple.references import RecentReference
from disciple.undo import UndoAction


@dataclass(frozen=True, slots=True)
class FollowUp:
    """A safely resolved follow-up for the existing one-action controller."""

    message: str
    allowed_tools: tuple[str, ...]


def _execute_local_action(
    database: Database,
    action_name: str,
    arguments: dict[str, object],
    *,
    now: datetime,
) -> ControlResult:
    call = validate_action_call(
        ActionCall(
            action_name,
            arguments,
            source="workflow",
        )
    )
    result = ControlActionService(database).execute(call, now=now)
    return control_result_from_action_result(database, result, rounds=0)


def execute_bounded_workflow(
    database: Database,
    message: str,
    references: tuple[RecentReference, ...],
    *,
    now: datetime,
    execute_direct_modifications: bool = False,
) -> ControlResult | FollowUp | None:
    """Handle only explicit, tightly related workflows with deterministic state."""
    compound = _project_and_note_names(message)
    if compound is not None:
        project_name, note_title = compound
        return _create_project_and_link_note(
            database, project_name=project_name, note_title=note_title
        )

    recent_project = _first_reference(references, "project")
    link_match = re.fullmatch(
        r"\s*(?:please\s+)?(?:link|attach|add)\s+(?:the\s+)?"
        r"(?P<note>.+?)(?:\s+note)?\s+(?:to|under)\s+"
        r"(?:it|that(?:\s+project)?|the project)"
        r"\s*[.!]?\s*",
        message,
        flags=re.IGNORECASE,
    )
    if link_match:
        if recent_project is None:
            return ControlResult(
                reply="Which project do you want to link that note to?",
                rounds=0,
            )
        return _link_note_to_project(
            database,
            note_title=_clean_name(link_match.group("note")),
            project_id=recent_project.record_id,
        )

    text = " ".join(message.casefold().split()).rstrip(".!")
    recent_habit = _first_reference(references, "habit")
    non_negotiable = re.fullmatch(
        r"(?:please\s+)?make\s+(?:it|that)\s+non[- ]negotiable"
        r"(?:\s+actually)?",
        text,
    )
    weekdays = re.fullmatch(
        r"(?:please\s+)?make\s+(?:it|that)\s+(?:only\s+)?weekdays"
        r"(?:\s+actually)?",
        text,
    )
    if non_negotiable or weekdays:
        if recent_habit is None:
            return ControlResult(
                reply="Which habit do you want to change?",
                rounds=0,
            )
        if non_negotiable:
            if not execute_direct_modifications:
                return FollowUp(
                    f'Make habit "{recent_habit.label}" non-negotiable.',
                    ("update_habit",),
                )
            return _execute_local_action(
                database,
                "update_habit",
                {
                    "name": recent_habit.label,
                    "non_negotiable": True,
                },
                now=now,
            )
        if not execute_direct_modifications:
            return FollowUp(
                f'Change habit "{recent_habit.label}" to weekdays.',
                ("update_habit",),
            )
        return _execute_local_action(
            database,
            "update_habit",
            {"name": recent_habit.label, "schedule": "weekdays"},
            now=now,
        )

    rename_match = re.fullmatch(
        r"\s*(?:please\s+)?rename\s+(?:it|that)\s+(?:to\s+)?(.+?)\s*[.!]?\s*",
        message,
        flags=re.IGNORECASE,
    )
    primary = references[0] if references else None
    if rename_match and primary is None:
        return ControlResult(
            reply="Which item do you want to rename?",
            rounds=0,
        )
    if rename_match and primary is not None:
        new_name = _clean_name(rename_match.group(1))
        tool = {
            "note": "update_note",
            "habit": "update_habit",
            "project": "update_project",
            "event": "update_event",
        }.get(primary.entity)
        if tool and new_name:
            if not execute_direct_modifications:
                noun = (
                    "title"
                    if primary.entity in {"note", "event"}
                    else "name"
                )
                return FollowUp(
                    f'Rename {primary.entity} "{primary.label}" '
                    f'{noun} to "{new_name}".',
                    (tool,),
                )
            arguments: dict[str, object]
            if primary.entity == "note":
                arguments = {"note_id": primary.record_id, "title": new_name}
            elif primary.entity == "habit":
                arguments = {"name": primary.label, "new_name": new_name}
            elif primary.entity == "project":
                arguments = {
                    "project_id": primary.record_id,
                    "new_name": new_name,
                }
            else:
                arguments = {"event_id": primary.record_id, "title": new_name}
            return _execute_local_action(
                database, tool, arguments, now=now
            )

    time_match = re.fullmatch(
        r"\s*(?:wait[, ]+\s*)?(?:please\s+)?"
        r"(?:make|move|set)\s+(?:it|that)\s+(?:to\s+)?"
        r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?"
        r"\s*(?P<period>am|pm)?\s*[.!]?\s*",
        message,
        flags=re.IGNORECASE,
    )
    recent_event = _first_reference(references, "event")
    if time_match and recent_event is None:
        return ControlResult(
            reply="Which calendar event do you want to move?",
            rounds=0,
        )
    if time_match and recent_event is not None:
        event = database.get_event(recent_event.record_id)
        hour = int(time_match.group("hour"))
        minute = int(time_match.group("minute") or "0")
        period = time_match.group("period")
        if not 1 <= hour <= 12 or not 0 <= minute <= 59:
            return None
        if period is None:
            period = event.start_datetime.strftime("%p").casefold()
        when = f"{hour}:{minute:02d} {period.upper()}"
        if not execute_direct_modifications:
            return FollowUp(
                f'Move event "{event.title}" to {when}.',
                ("update_event",),
            )
        return _execute_local_action(
            database,
            "update_event",
            {"event_id": event.id, "when": when},
            now=now,
        )
    return None


def _project_and_note_names(message: str) -> tuple[str, str] | None:
    match = re.fullmatch(
        r"\s*(?:please\s+)?create\s+(?:a\s+)?project\s+"
        r"(?:called|named)\s+(?P<project>.+?)\s+and\s+"
        r"(?:link|attach|add)\s+(?:the\s+)?(?P<note>.+?)"
        r"(?:\s+note)?\s+(?:to|under)\s+(?:it|that|the project)"
        r"\s*[.!]?\s*",
        message,
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    project = _clean_name(match.group("project"))
    note = _clean_name(match.group("note"))
    return (project, note) if project and note else None


def _create_project_and_link_note(
    database: Database,
    *,
    project_name: str,
    note_title: str,
) -> ControlResult:
    notes = _matching_notes(database, note_title)
    if not notes:
        return ControlResult(
            reply=f'I couldn’t find a note called “{note_title}”.',
            rounds=0,
        )
    if len(notes) > 1:
        return ControlResult(
            reply=(
                f'I found {len(notes)} notes called “{note_title}”. '
                "Which one did you mean?"
            ),
            rounds=0,
        )
    projects = _matching_projects(database, project_name)
    if len(projects) > 1:
        return ControlResult(
            reply=(
                f'I found {len(projects)} projects called “{project_name}”. '
                "Which one did you mean?"
            ),
            rounds=0,
        )
    note = notes[0]
    existing = projects[0] if projects else None
    if existing is not None and existing.archived:
        return ControlResult(
            reply=(
                f'Project “{existing.name}” is archived. '
                "Bring it back before linking the note?"
            ),
            rounds=0,
            references=(
                RecentReference("project", existing.id, existing.name),
            ),
        )
    if existing is not None and note.project_id == existing.id:
        return ControlResult(
            reply=f'“{note.title}” is already linked to “{existing.name}”.',
            rounds=0,
            references=(
                RecentReference("project", existing.id, existing.name),
                RecentReference("note", note.id, note.title),
            ),
        )

    call = ActionCall(
        action_name="create_project_and_link_note",
        arguments={
            "project_name": project_name,
            "note_id": note.id,
        },
        source="workflow",
        relevant_record_ids=(note.id,),
        validation_status="validated",
    )
    before = note
    created: Project | None = None
    project = existing
    try:
        if project is None:
            created = database.create_project(project_name)
            project = created
        database.update_note(
            note.id,
            note.title,
            note.body,
            note.tags,
            project_id=project.id,
        )
    except Exception:
        if created is not None:
            try:
                database.delete_project(created.id)
            except (KeyError, ValueError):
                pass
        raise

    def inverse(current: Database) -> None:
        current.restore_note(before)
        if created is not None:
            current.delete_project(created.id)

    action = UndoAction(
        f'creating project “{project.name}” and linking “{note.title}”',
        inverse,
    )
    message = (
        f'Created project “{project.name}” and linked “{note.title}” to it.'
        if created is not None
        else f'Linked “{note.title}” to “{project.name}”.'
    )
    committed_note = database.get_note(note.id)
    committed_project = database.get_project(project.id)
    if committed_note.project_id != committed_project.id:
        raise RuntimeError("The project-note workflow did not commit fully.")
    result = ActionResult(
        action_name=call.action_name,
        committed=True,
        affected_record_ids=(project.id, note.id),
        previous_state=before,
        visible_message=message,
        undo_operation=action,
        refresh_domains=("projects", "notes", "today"),
    )
    return ControlResult(
        reply=result.visible_message,
        rounds=0,
        changed=True,
        undo=action,
        references=(
            RecentReference("project", project.id, project.name),
            RecentReference("note", note.id, note.title),
        ),
        action_result=result,
    )


def _link_note_to_project(
    database: Database,
    *,
    note_title: str,
    project_id: int,
) -> ControlResult:
    notes = _matching_notes(database, note_title)
    if not notes:
        return ControlResult(
            reply=f'I couldn’t find a note called “{note_title}”.',
            rounds=0,
        )
    if len(notes) > 1:
        return ControlResult(
            reply=(
                f'I found {len(notes)} notes called “{note_title}”. '
                "Which one did you mean?"
            ),
            rounds=0,
        )
    project = database.get_project(project_id)
    note = notes[0]
    if note.project_id == project.id:
        return ControlResult(
            reply=f'“{note.title}” is already linked to “{project.name}”.',
            rounds=0,
            references=(
                RecentReference("project", project.id, project.name),
                RecentReference("note", note.id, note.title),
            ),
        )
    call = ActionCall(
        action_name="update_note",
        arguments={"note_id": note.id, "project_id": project.id},
        source="workflow",
        relevant_record_ids=(note.id, project.id),
        validation_status="validated",
    )
    before = note
    database.update_note(
        note.id,
        note.title,
        note.body,
        note.tags,
        project_id=project.id,
    )
    committed_note = database.get_note(note.id)
    if committed_note.project_id != project.id:
        raise RuntimeError("The note link did not commit.")
    undo = UndoAction(
        f'linking “{note.title}” to “{project.name}”',
        lambda current, before=before: current.restore_note(before),
    )
    result = ActionResult(
        action_name=call.action_name,
        committed=True,
        affected_record_ids=(note.id,),
        previous_state=before,
        visible_message=f'Linked “{note.title}” to “{project.name}”.',
        undo_operation=undo,
        refresh_domains=("notes", "projects"),
    )
    return ControlResult(
        reply=result.visible_message,
        rounds=0,
        changed=True,
        undo=undo,
        references=(
            RecentReference("project", project.id, project.name),
            RecentReference("note", note.id, note.title),
        ),
        action_result=result,
    )


def _matching_notes(database: Database, title: str) -> list[Note]:
    folded = title.casefold()
    return [
        note
        for note in database.list_notes()
        if note.title.casefold() == folded
    ]


def _matching_projects(database: Database, name: str) -> list[Project]:
    folded = name.casefold()
    return [
        project
        for project in database.list_projects(include_archived=True)
        if project.name.casefold() == folded
    ]


def _first_reference(
    references: tuple[RecentReference, ...], entity: str
) -> RecentReference | None:
    return next(
        (reference for reference in references if reference.entity == entity),
        None,
    )


def _clean_name(value: str) -> str:
    clean = value.strip().strip("\"'“”‘’").strip()
    clean = re.sub(r"\s+(?:note|project)$", "", clean, flags=re.IGNORECASE)
    return clean.strip()
