"""Regressions found while auditing the AI reliability pass.

Each test here reproduces a defect that was demonstrated before its fix, so a
future change cannot quietly reintroduce it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from disciple.context import ContextBuilder, ContextLimits
from disciple.control import (
    STABLE_ACTIONS,
    action_definitions_text,
    action_tool_definitions,
)
from disciple.db import Database
from disciple.local_intents import handle_local_intent
from disciple.settings import chat_capable_models, model_deprecation_warning

ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 25, 10, 0, tzinfo=ZONE)


def _remember(database: Database, session_id: int, phrase: str) -> None:
    result = handle_local_intent(
        database, session_id, f"remember that {phrase}", now=NOW
    )
    assert result is not None and result.changed


def test_saved_memory_beyond_the_always_cap_stays_reachable() -> None:
    """A remembered fact must never become permanently invisible.

    Every explicit memory is stored as always-included, but only a few of
    those fit the always-include budget. The overflow has to remain
    retrievable by relevance, or Disciple would confirm "Remembered" and then
    behave as though it never happened.
    """
    database = Database(":memory:")
    session_id = database.create_chat_session("Memory").id
    for phrase in (
        "i like chocolate",
        "i prefer evening workouts",
        "i am vegetarian",
        "i hate early meetings",
        "i love dark roast coffee",
        "i prefer short answers",
    ):
        _remember(database, session_id, phrase)
    assert len(database.list_notes(context_only=True)) == 6

    # The oldest memory is pushed out of the always-included set...
    always = database.list_always_context_notes(5)
    assert all("chocolate" not in note.body.lower() for note in always)

    # ...but a question about it still retrieves it.
    context = ContextBuilder(database).build("do i like chocolate?")
    assert "chocolate" in context.lower()
    assert len(context) <= ContextLimits().max_characters + 200
    database.close()


def test_relevant_retrieval_never_duplicates_always_included_notes() -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Memory").id
    _remember(database, session_id, "i like chocolate")
    context = ContextBuilder(database).build("chocolate please")
    assert context.lower().count("i like chocolate") == 1
    database.close()


def test_unrouted_action_request_still_exposes_write_actions() -> None:
    """Without a route (an explicit /do override) writes must stay possible."""
    text = action_definitions_text(())
    for name in ("create_note", "create_project", "create_event"):
        assert name in text
    names = [item["function"]["name"] for item in action_tool_definitions(())]
    assert set(STABLE_ACTIONS) <= set(names)
    assert "no_action" in names and "request_clarification" in names


def test_routed_request_stays_narrow_for_token_efficiency() -> None:
    names = [
        item["function"]["name"]
        for item in action_tool_definitions(("save_context_note",))
    ]
    assert names == [
        "save_context_note",
        "request_clarification",
        "no_action",
    ]
    text = action_definitions_text(("save_context_note",))
    assert "create_event" not in text
    assert len(text) < 500


def test_multi_domain_allowlist_keeps_the_no_action_escape_hatch() -> None:
    tools = ("update_note", "update_habit", "update_project", "update_event")
    names = [
        item["function"]["name"] for item in action_tool_definitions(tools)
    ]
    assert set(tools) <= set(names)
    assert "no_action" in names


def test_provider_listed_models_are_never_hidden_by_disciple() -> None:
    """Disciple must not drop a usable model on an unverified claim."""
    listing = [
        "openai/gpt-oss-20b",
        "llama-3.1-8b-instant",
        "llama-3.3-70b-versatile",
    ]
    assert chat_capable_models(listing) == listing
    assert chat_capable_models(listing, on_date=date(2030, 1, 1)) == listing
    assert model_deprecation_warning("llama-3.1-8b-instant") == ""
    # Genuinely incompatible models are still excluded.
    assert chat_capable_models(["whisper-large-v3"]) == []


def test_action_prompt_size_is_bounded_for_every_route() -> None:
    """Routed action prompts stay small enough for inexpensive models."""
    for tools in (
        ("save_context_note",),
        ("create_project",),
        ("create_event",),
        ("complete_habit",),
        ("create_project", "update_note"),
    ):
        text = action_definitions_text(tools)
        assert len(text) < 900, (tools, len(text))


def test_single_day_hour_block_commits_without_a_time_question() -> None:
    """"Schedule 8 hours for X next Monday" is a work block, not an appointment.

    It used to fall into the missing-start-time parser, which would have
    created a one hour event titled "8 hours for X".
    """
    database = Database(":memory:")
    session_id = database.create_chat_session("Block").id
    database.create_project("Live Reliability Test", "")
    result = handle_local_intent(
        database,
        session_id,
        "Schedule 8 hours for Live Reliability Test next Monday.",
        now=NOW,
    )
    assert result is not None and result.changed
    assert "Monday, July 27" in result.reply
    events = database.list_events()
    assert len(events) == 1
    event = events[0]
    assert event.title == "Live Reliability Test work"
    assert event.start_datetime.astimezone(ZONE).date() == date(2026, 7, 27)
    minutes = int(
        (event.end_datetime - event.start_datetime).total_seconds() // 60
    )
    assert minutes == 8 * 60
    database.close()


def test_hour_block_larger_than_a_day_asks_instead_of_guessing() -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Block").id
    database.create_project("NEO", "")
    result = handle_local_intent(
        database, session_id, "schedule 40 hours for NEO next Monday", now=NOW
    )
    assert result is not None and not result.changed
    assert "more than one day" in result.reply
    assert database.list_events() == []
    database.close()


def test_event_titles_drop_articles_and_trailing_day_qualifiers() -> None:
    """"add a dentist appointment next Tuesday at 3 pm" titled the event
    "a dentist appointment next" before this fix."""
    cases = {
        "add a dentist appointment next Tuesday at 3 pm": (
            "dentist appointment",
            date(2026, 7, 28),
        ),
        "add an interview this Thursday at 11 am": (
            "interview",
            date(2026, 7, 30),
        ),
        "schedule lunch with Sam friday at 1 pm": (
            "lunch with Sam",
            date(2026, 7, 31),
        ),
        "Sunday i have a meeting at 7 pm": ("meeting", date(2026, 7, 26)),
    }
    for message, (expected_title, expected_day) in cases.items():
        database = Database(":memory:")
        session_id = database.create_chat_session("Event").id
        result = handle_local_intent(database, session_id, message, now=NOW)
        assert result is not None and result.changed, message
        events = database.list_events()
        assert len(events) == 1, message
        assert events[0].title == expected_title, message
        assert (
            events[0].start_datetime.astimezone(ZONE).date() == expected_day
        ), message
        database.close()


def test_ordinary_appointment_without_a_time_still_asks_for_one() -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Event").id
    result = handle_local_intent(
        database, session_id, "put dentist tuesday", now=NOW
    )
    assert result is not None and not result.changed
    assert "time" in result.reply.lower()
    assert database.list_events() == []
    database.close()


def test_forty_hour_schedule_is_exact_and_grouped(
) -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Schedule").id
    database.create_project("NEO", "About minecraft movies")
    ask = handle_local_intent(
        database,
        session_id,
        "i want to plan to work on this project next week, "
        "schedule 40 hours of work time",
        now=NOW,
    )
    assert ask is not None and not ask.changed
    done = handle_local_intent(
        database, session_id, "Just choose for me, I trust you", now=NOW
    )
    assert done is not None and done.changed and done.undo is not None
    events = database.list_events()
    minutes = sum(
        int((event.end_datetime - event.start_datetime).total_seconds() // 60)
        for event in events
    )
    assert minutes == 40 * 60
    assert {event.start_datetime.astimezone(ZONE).date() for event in events} == {
        date(2026, 7, 27) + timedelta(days=offset) for offset in range(5)
    }
    for event in events:
        assert event.start_datetime.utcoffset() == NOW.utcoffset()
    done.undo.apply(database)
    assert database.list_events() == []
    database.close()
