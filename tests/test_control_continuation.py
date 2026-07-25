from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from disciple.control import (
    ControlController,
    ControlError,
    execute_direct_read,
)
from disciple.db import Database


NOW = datetime(2026, 7, 24, 12, 0, tzinfo=ZoneInfo("Europe/Vilnius"))


def action(tool: str, **arguments: object) -> str:
    return json.dumps({"tool": tool, "arguments": arguments})


class FakeProvider:
    configured = True

    def __init__(self, responses: list[str]) -> None:
        self.responses = iter(responses)
        self.calls = 0

    def chat(self, messages):
        raise AssertionError

    def control(self, messages):
        self.calls += 1
        return next(self.responses)


def test_write_commits_once_without_continuation_and_can_undo() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            action(
                "create_habit",
                name="Gym",
                schedule="daily",
                non_negotiable=True,
            ),
            action("create_note", title="Duplicate", body="Must not run."),
        ]
    )
    result = ControlController(database, provider).run("Add Gym.", now=NOW)

    assert result.changed and result.undo is not None
    assert provider.calls == 1
    assert [habit.name for habit in database.list_habits()] == ["Gym"]
    assert database.list_notes() == []
    result.undo.apply(database)
    assert database.list_habits() == []
    assert database.list_notes() == []
    database.close()


def test_duplicate_action_objects_execute_only_once() -> None:
    database = Database(":memory:")
    duplicate = action("create_note", title="Once", body="Only once.")
    result = ControlController(
        database, FakeProvider([duplicate + "\n" + duplicate])
    ).run("Create a note.", now=NOW)

    assert result.changed and result.undo is not None
    assert [note.title for note in database.list_notes()] == ["Once"]
    database.close()


def test_unrelated_action_is_repaired_then_rejected_without_change() -> None:
    database = Database(":memory:")
    provider = FakeProvider(
        [
            action("search_notes", query="unrelated"),
            action("search_notes", query="still unrelated"),
        ]
    )
    with pytest.raises(ControlError, match="No changes"):
        ControlController(database, provider).run(
            "Create a habit.",
            now=NOW,
            require_action=True,
            allowed_tools=("create_habit",),
        )
    assert provider.calls == 2
    assert database.list_habits() == []
    database.close()


def test_action_prompt_exposes_only_route_allowed_tools() -> None:
    database = Database(":memory:")

    class CapturingProvider(FakeProvider):
        def control(self, messages):
            self.messages = messages
            return super().control(messages)

    provider = CapturingProvider(
        [action("create_habit", name="Reading", schedule="daily")]
    )
    result = ControlController(database, provider).run(
        "Create a daily habit named Reading.",
        now=NOW,
        require_action=True,
        allowed_tools=("create_habit",),
    )
    prompt = provider.messages[0]["content"]
    assert result.changed
    assert "- create_habit " in prompt
    assert "- search_notes " not in prompt
    assert "- create_note " not in prompt
    database.close()


def test_read_result_is_local_and_never_contains_completed_status() -> None:
    database = Database(":memory:")
    database.create_habit("Read")
    result = ControlController(
        database, FakeProvider([action("list_habits")])
    ).run("List habits.", now=NOW)

    assert "Read" in result.reply
    assert "Completed" not in result.reply
    assert result.changed is False
    database.close()


def test_unambiguous_today_read_needs_no_provider() -> None:
    database = Database(":memory:")
    database.create_habit("Reading")
    result = execute_direct_read(database, "get_today", now=NOW)
    assert "Reading" in result.reply
    assert result.rounds == 0
    database.close()


def test_control_prompt_remains_short_and_action_bound() -> None:
    database = Database(":memory:")

    class CapturingProvider(FakeProvider):
        def control(self, messages):
            self.messages = messages
            return super().control(messages)

    capturing = CapturingProvider([action("list_habits")])
    ControlController(database, capturing).run("List habits.", now=NOW)
    prompt = capturing.messages[0]["content"]
    # The instruction text (before the action schema listing) stays compact
    # and free of agent framing; the schema itself is bounded by the route's
    # allowlist.
    instructions = prompt.split("Available actions")[0]
    assert len(instructions) < 500
    assert "never claim an action succeeded" in prompt.lower()
    assert "execute_command" not in prompt
    database.close()
