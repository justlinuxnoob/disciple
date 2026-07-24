from __future__ import annotations

import pytest

from disciple.db import Database


def test_project_crud_status_archive_and_notes() -> None:
    database = Database(":memory:")
    project = database.create_project("Disciple", "Build the organizer")
    note = database.create_note(
        "Milestone",
        "Finish project support.",
        project_id=project.id,
    )

    assert database.list_projects()[0].status == "active"
    assert database.list_project_notes(project.id)[0].id == note.id
    assert database.get_note(note.id).project_name == "Disciple"

    updated = database.update_project(
        project.id,
        "Disciple",
        "Keep it understandable",
        status="paused",
    )
    assert updated.status == "paused"
    assert database.list_projects(status="paused")[0].id == project.id

    database.set_project_archived(project.id)
    assert database.list_projects() == []
    assert database.list_projects(include_archived=True)[0].archived
    database.close()


def test_project_rejects_invalid_status() -> None:
    database = Database(":memory:")
    with pytest.raises(ValueError):
        database.create_project("Invalid", status="someday")
    database.close()

