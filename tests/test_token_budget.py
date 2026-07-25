"""Prompt and context payloads must stay bounded for cheap models."""

from disciple.chat_stream import bounded_history
from disciple.context import ContextBuilder, ContextLimits
from disciple.db import Database
from disciple.prompts import chat_system_prompt, control_system_prompt
from disciple.settings import PromptSections, load_prompt_sections


def test_default_chat_system_prompt_is_compact() -> None:
    prompt = chat_system_prompt("normal")
    assert len(prompt) < 1_400


def test_default_control_prompt_is_compact() -> None:
    prompt = control_system_prompt()
    assert len(prompt) < 700


def test_personal_context_respects_total_character_budget() -> None:
    database = Database(":memory:")
    for index in range(10):
        database.create_note(
            f"Context {index}",
            "detail " * 400,
            is_context=True,
            use_as_context=True,
            always_include=index < 5,
        )
    context = ContextBuilder(database).build("tell me about detail")
    limits = ContextLimits()
    assert 0 < len(context) <= limits.max_characters + 100
    database.close()


def test_bounded_history_caps_messages_and_characters() -> None:
    messages = [
        {"role": "user", "content": f"message {index} " + "x" * 5_000}
        for index in range(60)
    ]
    bounded = bounded_history(messages)
    assert len(bounded) <= 24
    assert all(len(m["content"]) <= 4_001 for m in bounded)
    assert sum(len(m["content"]) for m in bounded) <= 16_000 + 4_001
    # The newest message is always kept.
    assert bounded[-1]["content"].startswith("message 59")


def test_bounded_history_preserves_short_conversations() -> None:
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    assert bounded_history(messages) == messages


def test_custom_prompt_sections_survive_reload() -> None:
    database = Database(":memory:")
    from disciple.settings import save_prompt_sections

    save_prompt_sections(
        database,
        PromptSections(
            conversation_style="Be brief.",
            organizer_behavior="Match the request.",
            personal_preference="Answer in Lithuanian.",
        ),
    )
    loaded = load_prompt_sections(database)
    assert loaded.conversation_style == "Be brief."
    assert loaded.personal_preference == "Answer in Lithuanian."
    prompt = chat_system_prompt(
        "normal",
        style=loaded.conversation_style,
        personal=loaded.personal_preference,
    )
    assert "Be brief." in prompt
    assert "Lithuanian" in prompt
    # The fixed safety core is always present regardless of edits.
    assert "never claim" in prompt.lower()
    database.close()


def test_empty_style_falls_back_to_default() -> None:
    import pytest
    from disciple.settings import save_prompt_sections

    database = Database(":memory:")
    with pytest.raises(ValueError):
        save_prompt_sections(
            database,
            PromptSections(conversation_style="   "),
        )
    database.close()
