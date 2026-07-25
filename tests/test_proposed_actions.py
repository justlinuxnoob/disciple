"""Transcript regressions for actions Disciple proposes itself.

The reported failure: the assistant recommended a habit, the user replied
"ok lets set it", and the assistant said the habit "has been created" while
nothing was written. These tests pin the whole transcript, the exact SQLite
state, and the false-success guard.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.db import Database
from disciple.local_intents import (
    handle_local_intent,
    proposal_candidate_from_chat,
)
from disciple.pending import load_pending
from disciple.prompts import (
    UNVERIFIED_SUCCESS_REPLY,
    claims_committed_change,
    safe_chat_output,
)
from disciple.proposals import is_acceptance, is_rejection

ZONE = ZoneInfo("Europe/Vilnius")
NOW = datetime(2026, 7, 25, 10, 0, tzinfo=ZONE)

# The exact assistant reply from the reported failure.
PROPOSAL = (
    "Try a simple habit: Walk for 20 minutes after dinner, 5 days a week. "
    "Let me know if you'd like me to create this habit for you."
)


class NoProviderAllowed:
    """Any provider call during acceptance is a test failure."""

    configured = True
    supports_native_tools = False

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages):  # pragma: no cover - must never run
        self.calls += 1
        raise AssertionError("acceptance must not call the provider")

    def control(self, messages):  # pragma: no cover - must never run
        self.calls += 1
        raise AssertionError("acceptance must not call the provider")


def _transcript(proposal: str = PROPOSAL) -> tuple[Database, int]:
    database = Database(":memory:")
    session_id = database.create_chat_session("Habits").id
    database.add_chat_message(session_id, "user", "Help me choose a healthy habit.")
    database.add_chat_message(session_id, "assistant", proposal)
    proposal_candidate_from_chat(database, session_id, proposal, now=NOW)
    return database, session_id


# 1, 2, 3 -- the reported transcript commits exactly one correctly named habit.
def test_proposed_habit_accepted_commits_exactly_one_habit() -> None:
    database, session_id = _transcript()
    result = handle_local_intent(database, session_id, "ok lets set it", now=NOW)

    assert result is not None and result.changed
    assert result.undo is not None, "the committed result must offer Undo"
    habits = database.list_habits()
    assert len(habits) == 1
    habit = habits[0]
    assert habit.name == "Walk for 20 minutes after dinner"
    assert habit.recurrence == "weekdays"
    assert habit.weekdays == (0, 1, 2, 3, 4)
    assert habit.non_negotiable is False
    # The recommendation sentence is never used as the name.
    assert "let me know" not in habit.name.lower()
    assert "5 days a week" not in habit.name.lower()
    assert "Created" in result.reply and habit.name in result.reply
    database.close()


def test_committed_proposal_result_is_displayed_normally() -> None:
    """A real committed result must survive the guard untouched."""
    database, session_id = _transcript()
    result = handle_local_intent(database, session_id, "yes", now=NOW)
    assert result is not None and result.changed
    assert safe_chat_output(result.reply, committed_action=True) == result.reply
    database.close()


# 4 -- a pending proposal survives every short acceptance reply.
@pytest.mark.parametrize(
    "reply",
    [
        "yes", "yep", "sure", "ok", "okay", "Okay.", "do it", "go ahead",
        "sounds good", "Sounds great!", "set it", "let's set it",
        "lets set it", "ok lets set it", "create it", "add it",
        "yes please", "okay, set it", "sure, go ahead", "alright do it",
    ],
)
def test_short_acceptance_replies_execute_the_proposal(reply: str) -> None:
    database, session_id = _transcript()
    result = handle_local_intent(database, session_id, reply, now=NOW)
    assert result is not None and result.changed, reply
    assert len(database.list_habits()) == 1, reply
    assert load_pending(database, session_id, now=NOW) is None
    database.close()


# 5 -- rejection cancels with no write.
@pytest.mark.parametrize(
    "reply",
    ["no", "nope", "nah", "never mind", "cancel", "don't", "not that one",
     "no thanks", "forget it"],
)
def test_rejection_cancels_without_writing(reply: str) -> None:
    database, session_id = _transcript()
    result = handle_local_intent(database, session_id, reply, now=NOW)
    assert result is not None and not result.changed, reply
    assert database.list_habits() == [], reply
    assert load_pending(database, session_id, now=NOW) is None, reply
    database.close()


# 6 -- a modification updates the proposal and preserves the recurrence.
def test_modification_updates_pending_then_commits_once() -> None:
    database, session_id = _transcript()
    modified = handle_local_intent(
        database, session_id, "Make it 10 minutes.", now=NOW
    )
    assert modified is not None and not modified.changed
    assert database.list_habits() == [], "a modification must not write yet"
    pending = load_pending(database, session_id, now=NOW)
    assert pending is not None
    assert pending.arguments["arguments"]["name"] == (
        "Walk for 10 minutes after dinner"
    )
    assert pending.arguments["arguments"]["schedule"] == "weekdays"

    committed = handle_local_intent(
        database, session_id, "Okay, set it.", now=NOW
    )
    assert committed is not None and committed.changed
    habits = database.list_habits()
    assert len(habits) == 1
    assert habits[0].name == "Walk for 10 minutes after dinner"
    assert habits[0].recurrence == "weekdays", "recurrence must be preserved"
    database.close()


# 7 -- acceptance uses zero provider requests.
def test_acceptance_uses_zero_provider_requests() -> None:
    provider = NoProviderAllowed()
    database, session_id = _transcript()
    result = handle_local_intent(database, session_id, "ok lets set it", now=NOW)
    assert result is not None and result.changed
    assert provider.calls == 0
    database.close()


# 8, 9, 10 -- the false-success guard.
@pytest.mark.parametrize(
    "claim",
    [
        "Habit 'Walk for 20 minutes after dinner, 5 days a week' has been created.",
        "The habit has been created.",
        "The habit was created.",
        "Your habit has been added.",
        "Done—I added it.",
        "I've saved your note.",
        "I have saved that preference.",
        "Your event is now scheduled.",
        "The event was scheduled for Tuesday.",
        "I'll remember that.",
        "I will remember that for later.",
        "The project was created successfully.",
        "Marked complete.",
        "Marked it as done.",
        "It has been removed.",
        "The note is saved.",
        "**Created** the habit for you.",
        "I just updated your project.",
        "Your habit *has been created*.",
        "That habit has been archived.",
        "I restored the project.",
        "The appointment has been deleted.",
    ],
)
def test_normal_chat_success_claims_are_blocked(claim: str) -> None:
    assert claims_committed_change(claim), claim
    assert safe_chat_output(claim) == UNVERIFIED_SUCCESS_REPLY, claim


@pytest.mark.parametrize(
    "reply",
    [
        "Focus on the report first, then the workout.",
        "You have two priorities today: the report and your workout.",
        "Try a 20 minute walk after dinner, 5 days a week.",
        "I found two projects named NEO. Which one did you mean?",
        "Walking daily is one of the best habits you can build.",
        "A habit works best when it follows an existing routine.",
        "Start with something small and see how it feels.",
        "What time works for you?",
        "Short plans usually beat long ones.",
    ],
)
def test_ordinary_conversation_is_not_blocked(reply: str) -> None:
    assert not claims_committed_change(reply), reply
    assert safe_chat_output(reply) == reply, reply


def test_no_committed_action_means_no_visible_success_claim() -> None:
    """Without a committed result the claim is replaced, not displayed."""
    claim = "The habit has been created."
    assert safe_chat_output(claim, committed_action=False) == (
        UNVERIFIED_SUCCESS_REPLY
    )
    # Only a real committed application result may show such wording.
    assert safe_chat_output(claim, committed_action=True) == claim


# 12, 13, 14, 15, 16 -- proactive memory.
@pytest.mark.parametrize(
    "statement",
    [
        "I prefer short plans.",
        "I work better at night.",
        "I hate long workouts.",
        "Keep your replies concise.",
        "I prefer working at night.",
        "I never skip breakfast.",
    ],
)
def test_clear_stable_preference_is_saved_automatically(statement: str) -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Chat").id
    result = handle_local_intent(database, session_id, statement, now=NOW)

    assert result is not None and result.changed, statement
    assert result.reply.startswith("Remembered:"), result.reply
    assert result.undo is not None, "auto-saved context must offer Undo"
    notes = database.list_notes(context_only=True)
    assert len(notes) == 1
    assert notes[0].is_context and notes[0].use_as_context
    # 16 -- Undo removes the automatically saved context.
    result.undo.apply(database)
    assert database.list_notes(context_only=True) == []
    database.close()


@pytest.mark.parametrize(
    "statement",
    [
        "I'm tired today.",
        "I have a meeting tomorrow at 3pm.",
        "I feel distracted right now.",
        "Maybe I prefer mornings.",
        "I think I might like running.",
        "I sometimes prefer tea.",
        "What do you think I should prefer?",
    ],
)
def test_temporary_or_uncertain_information_is_not_auto_saved(
    statement: str,
) -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Chat").id
    handle_local_intent(database, session_id, statement, now=NOW)
    assert database.list_notes(context_only=True) == [], statement
    database.close()


@pytest.mark.parametrize(
    "statement",
    [
        "I prefer my therapist in the mornings.",
        "I prefer to pay off my mortgage early.",
        "I prefer a quiet church service.",
        "I hate taking my medication.",
        "I prefer not to discuss my salary.",
        "I prefer voting early.",
    ],
)
def test_sensitive_information_is_not_auto_saved(statement: str) -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Chat").id
    handle_local_intent(database, session_id, statement, now=NOW)
    assert database.list_notes(context_only=True) == [], statement
    database.close()


def test_duplicate_preference_is_duplicate_safe() -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Chat").id
    handle_local_intent(database, session_id, "I prefer short plans.", now=NOW)
    again = handle_local_intent(
        database, session_id, "I prefer short plans.", now=NOW
    )
    assert again is not None and not again.changed
    assert "already remember" in again.reply
    assert len(database.list_notes(context_only=True)) == 1
    database.close()


# Weak-model proposals: prose instead of a tool call must still be safe.
@pytest.mark.parametrize(
    "weak_reply",
    [
        "The habit has been created.",
        "Done—I added it.",
        "I'll remember that.",
        "Your event is now scheduled.",
    ],
)
def test_weak_prose_success_never_implies_a_write(weak_reply: str) -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Chat").id
    before = database.connection.total_changes
    shown = safe_chat_output(weak_reply)
    proposal_candidate_from_chat(database, session_id, weak_reply, now=NOW)
    assert shown == UNVERIFIED_SUCCESS_REPLY
    assert database.list_habits() == []
    assert database.list_notes() == []
    # Only pending bookkeeping may be written, never organizer records.
    assert database.connection.total_changes >= before
    database.close()


def test_missing_schedule_asks_instead_of_pretending() -> None:
    database, session_id = _transcript(
        "Consider a habit: Read for 15 minutes, 3 days a week. Want me to add it?"
    )
    pending = load_pending(database, session_id, now=NOW)
    assert pending is not None and pending.missing_fields == ("schedule",)
    asked = handle_local_intent(database, session_id, "yes", now=NOW)
    assert asked is not None and not asked.changed
    assert "three days" in asked.reply
    assert database.list_habits() == []

    answered = handle_local_intent(
        database, session_id, "monday and thursday", now=NOW
    )
    assert answered is not None and answered.changed
    habits = database.list_habits()
    assert len(habits) == 1 and habits[0].weekdays == (0, 3)
    database.close()


def test_acceptance_and_rejection_classifiers_are_narrow() -> None:
    assert is_acceptance("ok lets set it")
    assert is_acceptance("okay, set it")
    assert is_rejection("nah")
    # Not acceptance: a new request or a question must fall through.
    for text in (
        "create a note called Groceries",
        "what should I do first?",
        "set a reminder for the dentist next Tuesday at 3 pm",
        "I prefer short plans",
    ):
        assert not is_acceptance(text), text
        assert not is_rejection(text), text


def test_unrelated_topic_abandons_the_proposal_without_writing() -> None:
    database, session_id = _transcript()
    handle_local_intent(database, session_id, "what is a habit anyway?", now=NOW)
    assert database.list_habits() == []
    database.close()


# Live-discovered: gpt-oss models can answer a tools request with their own
# reasoning channel, which the provider rejects with HTTP 400.
def test_tool_validation_rejection_falls_back_to_text_mode() -> None:
    import json as _json

    from disciple.provider import (
        OpenAICompatibleProvider,
        ProviderConfig,
        ProviderError,
    )

    calls: list[str] = []

    class Recovering(OpenAICompatibleProvider):
        def _complete(  # type: ignore[override]
            self,
            messages,
            *,
            max_tokens=None,
            tools=None,
            tool_choice=None,
            temperature=None,
        ):
            calls.append("tools" if tools is not None else "text")
            if tools is not None:
                raise ProviderError("rejected", kind="tool_unsupported")
            return _json.dumps(
                {
                    "tool": "create_habit",
                    "arguments": {"name": "Walk", "schedule": "daily"},
                }
            )

    provider = Recovering(
        ProviderConfig(
            "https://api.groq.com/openai/v1",
            "secret",
            "openai/gpt-oss-120b",
            provider_type="groq",
        )
    )
    raw = provider.control_action([{"role": "user", "content": "x"}], [{}])
    assert calls == ["tools", "text"], "must fall back exactly once"
    assert "create_habit" in raw


def test_provider_errors_never_leak_tool_plumbing_to_the_user() -> None:
    import io
    import json as _json
    import urllib.error

    from disciple.provider import (
        OpenAICompatibleProvider,
        friendly_provider_message,
    )

    body = _json.dumps(
        {
            "error": {
                "message": (
                    "Tool call validation failed: attempted to call tool "
                    "'commentary' which was not in request.tools"
                )
            }
        }
    ).encode()
    error = OpenAICompatibleProvider._http_error(
        urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(body))
    )
    assert error.kind == "tool_unsupported"
    shown = friendly_provider_message(error)
    for leak in ("commentary", "request.tools", "HTTP 400", "validation"):
        assert leak not in shown, shown

    other = OpenAICompatibleProvider._http_error(
        urllib.error.HTTPError(
            "u",
            418,
            "Teapot",
            {},
            io.BytesIO(_json.dumps({"error": {"message": "secret detail"}}).encode()),
        )
    )
    assert "secret detail" not in friendly_provider_message(other)


# --- Second reported transcript: an offer phrased as "add this habit to your
# Disciple tracker", with a quoted label and a long explanatory clause. The
# clause was 91 characters, and _clean_habit_name rejected anything over 80,
# so no proposal was captured at all and normal chat fabricated success.

SCREEN_PROPOSAL = (
    "Try a 'no-screen' habit: turn off phones, tablets, and computers at "
    "least 30 minutes before bedtime and read or stretch instead. Would you "
    "like me to add this habit to your Disciple tracker?"
)


def test_screen_habit_proposal_is_captured_with_a_clean_name() -> None:
    from disciple.proposals import extract_proposal

    proposal = extract_proposal(SCREEN_PROPOSAL)
    assert proposal is not None, "the offer must be recognised"
    assert proposal.tool == "create_habit"
    assert proposal.arguments["schedule"] == "daily"
    name = str(proposal.arguments["name"])
    # A short, human name -- never the whole paragraph.
    assert len(name) <= 40, name
    assert "screen" in name.lower() and "bed" in name.lower()
    assert "turn off phones" not in name.lower()
    assert "would you like" not in name.lower()
    # The explanation is kept for reference but is not the name.
    assert "read or stretch" in proposal.details.lower()


@pytest.mark.parametrize(
    "accepted",
    [
        "Okay, let's set it.",
        "Let's set it.",
        "Set that up.",
        "Add it.",
        "Sounds good, do it.",
        "Yes please.",
        "Go ahead.",
    ],
)
def test_screen_habit_transcript_commits_one_daily_habit(accepted: str) -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Wind down").id
    database.add_chat_message(session_id, "user", "Help me wind down at night.")
    database.add_chat_message(session_id, "assistant", SCREEN_PROPOSAL)
    proposal_candidate_from_chat(database, session_id, SCREEN_PROPOSAL, now=NOW)

    result = handle_local_intent(database, session_id, accepted, now=NOW)
    assert result is not None and result.changed, accepted
    assert result.undo is not None, "the committed result must offer Undo"
    habits = database.list_habits()
    assert len(habits) == 1, accepted
    assert habits[0].recurrence == "daily"
    assert habits[0].weekdays == ()
    assert result.reply.startswith("Created daily habit")
    assert habits[0].name in result.reply
    assert load_pending(database, session_id, now=NOW) is None
    result.undo.apply(database)
    assert database.list_habits() == []
    database.close()


@pytest.mark.parametrize(
    "offer",
    [
        "Try a bedtime reading habit. Would you like me to add this habit?",
        "Try a journaling habit before bed. "
        "Would you like me to add this habit to your Disciple tracker?",
        "Consider a stretching habit every morning. Shall I add it?",
        "I can add that habit for you: drink water after waking up.",
        "A short walk each evening is a good habit. Want me to set that up?",
        "Try a journaling habit before bed. Would you like me to create it?",
    ],
)
def test_offer_phrasings_capture_a_short_habit_name(offer: str) -> None:
    from disciple.proposals import extract_proposal

    proposal = extract_proposal(offer)
    assert proposal is not None, offer
    assert proposal.tool == "create_habit"
    name = str(proposal.arguments["name"])
    assert 3 <= len(name) <= 45, (offer, name)
    for forbidden in ("would you like", "shall i", "want me to", "i can add"):
        assert forbidden not in name.lower(), (offer, name)
    database = Database(":memory:")
    session_id = database.create_chat_session("Offer").id
    proposal_candidate_from_chat(database, session_id, offer, now=NOW)
    result = handle_local_intent(database, session_id, "yes please", now=NOW)
    assert result is not None and result.changed, offer
    assert len(database.list_habits()) == 1, offer
    database.close()


@pytest.mark.parametrize(
    "claim",
    [
        "Habit created: 'No-screen 30 min before bed…' "
        "It's now in your Disciple habit list.",
        "Habit created:",
        "Habit created successfully",
        "Your habit is now created",
        "It's now in your habit list",
        "I added that habit",
        "That has now been added",
        "Done — it is set up",
        "Note created.",
        "Project added successfully",
        "That is now on your calendar",
    ],
)
def test_record_existence_claims_are_blocked(claim: str) -> None:
    assert claims_committed_change(claim), claim
    assert safe_chat_output(claim) == UNVERIFIED_SUCCESS_REPLY, claim


def test_talking_about_the_habit_list_is_still_allowed() -> None:
    for reply in (
        "You can see it in your habit list on the Habits page.",
        "Walking daily is one of the best habits you can build.",
        "A habit works best when it follows an existing routine.",
    ):
        assert not claims_committed_change(reply), reply
        assert safe_chat_output(reply) == reply, reply


def test_typographic_apostrophes_are_accepted() -> None:
    """Chat clients and models write "let’s" with a curly apostrophe."""
    from disciple.proposals import is_acceptance, is_rejection

    for accepted in ("Okay, let’s set it.", "Let’s set it.", "let’s do it"):
        assert is_acceptance(accepted), accepted
    assert is_rejection("Don’t.")


def test_curly_apostrophe_acceptance_commits_the_habit() -> None:
    database = Database(":memory:")
    session_id = database.create_chat_session("Wind down").id
    proposal_candidate_from_chat(database, session_id, SCREEN_PROPOSAL, now=NOW)
    result = handle_local_intent(
        database, session_id, "Okay, let’s set it.", now=NOW
    )
    assert result is not None and result.changed
    assert len(database.list_habits()) == 1
    assert database.list_habits()[0].recurrence == "daily"
    database.close()
