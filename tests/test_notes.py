from __future__ import annotations

from disciple.db import Database


def test_note_creation_and_full_text_search() -> None:
    database = Database(":memory:")
    first = database.create_note(
        "Garden plan",
        "Plant rosemary beside the path.",
        "home, spring",
    )
    database.create_note("Reading list", "A short history of nearly everything.")

    assert [note.id for note in database.list_notes("rosemary")] == [first.id]
    assert [note.id for note in database.list_notes("gard")] == [first.id]
    assert [note.id for note in database.list_notes("spring")] == [first.id]
    database.close()


def test_note_update_keeps_fts_index_in_sync() -> None:
    database = Database(":memory:")
    note = database.create_note("Old title", "before")
    database.update_note(note.id, "New title", "after", "changed")

    assert database.list_notes("before") == []
    assert database.list_notes("old") == []
    assert database.list_notes("after")[0].id == note.id
    assert database.list_notes("changed")[0].id == note.id
    database.close()


def test_search_treats_fts_punctuation_as_plain_input() -> None:
    database = Database(":memory:")
    note = database.create_note("Question", "A safe search target")

    results = database.list_notes('"safe" target* :')

    assert [item.id for item in results] == [note.id]
    database.close()


def test_deleted_note_disappears_from_search() -> None:
    database = Database(":memory:")
    note = database.create_note("Temporary", "remove this")
    database.delete_note(note.id)

    assert database.list_notes() == []
    assert database.list_notes("temporary") == []
    database.close()


def test_context_properties_can_be_enabled_and_disabled() -> None:
    database = Database(":memory:")
    note = database.create_note(
        "Working style",
        "I work best after 10 AM.",
        use_as_context=True,
        always_include=True,
    )

    assert note.use_as_context
    assert note.always_include

    updated = database.update_note(
        note.id,
        note.title,
        note.body,
        note.tags,
        use_as_context=False,
        always_include=False,
    )
    assert not updated.use_as_context
    assert not updated.always_include
    database.close()
