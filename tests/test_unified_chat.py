from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.control import (
    ActionValidationError,
    ControlController,
    ControlError,
    parse_action_output,
)
from disciple.db import Database
from disciple.routing import (
    ACTION,
    AMBIGUOUS,
    AMBIGUOUS_REPLY,
    CHAT,
    route_message,
)


NOW = datetime(2026, 8, 1, 12, 0, tzinfo=ZoneInfo("Europe/Vilnius"))


class FakeProvider:
    configured = True

    def __init__(self, responses: list[str]) -> None:
        self.responses = iter(responses)
        self.messages: list[list[dict[str, str]]] = []

    def chat(self, messages):
        raise AssertionError("Action routing must not call chat().")

    def control(self, messages):
        self.messages.append(messages)
        return next(self.responses)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Create a note called Ideas.", ACTION),
        ("Add gym every Monday and Friday.", ACTION),
        ("Add a habit called Gym every Monday and Friday.", ACTION),
        ("What habits do I have today?", ACTION),
        ("Move my dentist appointment to 3 PM.", ACTION),
        ("Remember that I prefer evening workouts.", ACTION),
        ("What is a good workout routine?", CHAT),
        ("Help me think through my priorities.", CHAT),
        ("Explain habit formation.", CHAT),
        ("Should I exercise today?", CHAT),
        ("Help me organize my projects.", AMBIGUOUS),
    ],
)
def test_deterministic_message_routing(message: str, expected: str) -> None:
    assert route_message(message).route == expected


def test_route_overrides_are_removed() -> None:
    forced_action = route_message("/do Explain habit formation.")
    forced_chat = route_message("/ask Create a note called Ideas.")

    assert (forced_action.route, forced_action.message) == (
        ACTION,
        "Explain habit formation.",
    )
    assert (forced_chat.route, forced_chat.message) == (
        CHAT,
        "Create a note called Ideas.",
    )


def test_ambiguous_route_uses_one_short_question() -> None:
    assert route_message("Help me organize my projects.").route == AMBIGUOUS
    assert AMBIGUOUS_REPLY == (
        "Do you want me to change Disciple or just discuss this?"
    )


@pytest.mark.parametrize(
    "output",
    [
        '{"tool":"create_note","arguments":{"title":"Ideas","body":""}}',
        '{"action":"create_note","arguments":{"title":"Ideas","body":""}}',
        '{"action":"create_note","title":"Ideas","body":""}',
        '{"create_note":{"title":"Ideas","body":""}}',
        '{"name":"create_note","arguments":{"title":"Ideas","body":""}}',
        '{"tool_name":"create_note","parameters":{"title":"Ideas","body":""}}',
        (
            '{"function":{"name":"create_note","arguments":'
            '"{\\"title\\":\\"Ideas\\",\\"body\\":\\"\\"}"}}'
        ),
        (
            "I will create it.\n```json\n"
            '{"action":"create_note","title":"Ideas","body":""}'
            "\n```\nReady for confirmation."
        ),
    ],
)
def test_action_output_formats_normalize_to_canonical(output: str) -> None:
    request = parse_action_output(output)
    assert request is not None
    assert request.tool == "create_note"
    assert request.arguments == {"title": "Ideas", "body": ""}


def test_real_groq_habit_format_normalizes() -> None:
    output = """
    To create a daily habit for reading, I will use the action:
    ```json
    {
      "create_habit": {
        "name": "Reading",
        "schedule": "daily",
        "non_negotiable": true
      }
    }
    ```
    """
    request = parse_action_output(output)
    assert request is not None
    assert request.tool == "create_habit"
    assert request.arguments["non_negotiable"] is True


def test_real_groq_flat_note_format_normalizes() -> None:
    output = """
    To create a note with the given title and body, I will use this action:
    ```json
    {
      "action": "create_note",
      "title": "Exercise preference",
      "body": "I prefer exercising in the evening.",
      "tags": ""
    }
    ```
    """
    request = parse_action_output(output)
    assert request is not None
    assert request.tool == "create_note"
    assert request.arguments == {
        "title": "Exercise preference",
        "body": "I prefer exercising in the evening.",
        "tags": "",
    }


def test_unknown_and_multiple_actions_are_rejected() -> None:
    with pytest.raises(ActionValidationError, match="Unknown"):
        parse_action_output('{"action":"execute_command","command":"pwd"}')
    with pytest.raises(ActionValidationError, match="multiple different"):
        parse_action_output(
            '{"action":"get_today"}\n'
            '{"action":"list_habits","arguments":{}}'
        )


def test_one_short_repair_attempt_includes_error_and_shape() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            '{"action":"create_note","body":"Missing title"}',
            '{"action":"create_note","body":"Still missing title"}',
        ]
    )

    with pytest.raises(ControlError, match="No changes"):
        ControlController(database, provider).run("Create a note.", now=NOW)

    repair = provider.messages[1][-1]["content"]
    assert "missing: title" in repair
    assert '{"tool":"action_name","arguments":{}}' in repair
    assert "Return JSON only" in repair
    assert len(provider.messages) == 2
    assert database.list_notes() == []
    database.close()


def test_prose_action_response_is_failed_not_completed() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            "I would create that note for you.",
            "I still did not return JSON.",
        ]
    )
    with pytest.raises(ControlError, match="No changes"):
        ControlController(database, provider).run("Create a note.", now=NOW)
    assert len(provider.messages) == 2
    assert database.list_notes() == []
    database.close()


def test_invalid_output_after_repair_never_changes_database() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            '{"action":"create_note","body":"No title"}',
            '{"action":"unknown","title":"No body"}',
        ]
    )
    with pytest.raises(ControlError):
        ControlController(database, provider).run("Create a note.", now=NOW)
    assert database.list_notes() == []
    database.close()
