from __future__ import annotations

from disciple.context import ContextBuilder, ContextLimits
from disciple.db import Database


def test_only_opted_in_notes_are_selected() -> None:
    database = Database(":memory:")
    database.create_note("Private", "I prefer evening workouts.")
    enabled = database.create_note(
        "Exercise preference",
        "I prefer short evening workouts.",
        use_as_context=True,
    )

    context = ContextBuilder(database).build("Suggest an evening workout")

    assert enabled.title in context
    assert "Private" not in context
    database.close()


def test_always_context_and_relevant_context_have_clear_sections() -> None:
    database = Database(":memory:")
    database.create_note(
        "Priority",
        "My current priority is finishing Disciple.",
        use_as_context=True,
        always_include=True,
    )
    database.create_note(
        "Sleep",
        "I am trying to improve my sleep schedule.",
        use_as_context=True,
    )

    context = ContextBuilder(database).build("How can I improve sleep?")

    assert "[Personal context]" in context
    assert "Priority" in context
    assert "[Relevant notes]" in context
    assert "Sleep" in context
    database.close()


def test_context_limits_selection_and_truncation() -> None:
    database = Database(":memory:")
    for number in range(7):
        database.create_note(
            f"Always {number}",
            "preference " * 80,
            use_as_context=True,
            always_include=True,
        )
    for number in range(5):
        database.create_note(
            f"Relevant {number}",
            "sleep " * 80,
            use_as_context=True,
        )
    limits = ContextLimits(
        max_always_notes=2,
        max_relevant_notes=1,
        max_tokens=50,
        characters_per_token=4,
    )

    context = ContextBuilder(database, limits).build("sleep")

    assert len(context) <= limits.max_characters
    assert context.count("- Always") <= 2
    assert context.count("- Relevant") <= 1
    assert "…" in context
    database.close()


def test_disabled_context_note_is_never_retrieved() -> None:
    database = Database(":memory:")
    note = database.create_note(
        "Sunday",
        "I do not schedule meetings on Sundays.",
        use_as_context=True,
    )
    database.update_note(
        note.id,
        note.title,
        note.body,
        note.tags,
        use_as_context=False,
        always_include=False,
    )

    assert ContextBuilder(database).build("Sunday meetings") == ""
    database.close()

