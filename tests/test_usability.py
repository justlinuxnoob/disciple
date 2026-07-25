from __future__ import annotations

from disciple.chat_format import clean_generated_note
from disciple.db import Database
from disciple.interaction import (
    adaptive_sidebar_collapsed,
    chat_enter_action,
    page_shortcut,
)
from disciple.settings import (
    AppSettings,
    load_discovered_models,
    provider_config,
    save_discovered_models,
    save_settings,
)


class NoCredential:
    def resolve(self):
        from disciple.credentials import CredentialResult

        return CredentialResult("", "none")


def test_enter_sends_and_shift_enter_inserts_a_line() -> None:
    assert chat_enter_action(is_enter=True, shift=False) == "send"
    assert chat_enter_action(is_enter=True, shift=True) == "newline"
    assert (
        chat_enter_action(is_enter=True, shift=False, alt_or_super=True)
        == "none"
    )
    assert chat_enter_action(is_enter=False, shift=False) == "none"


def test_adaptive_sidebars_preserve_room_for_content() -> None:
    assert adaptive_sidebar_collapsed(699)
    assert not adaptive_sidebar_collapsed(700)
    assert not adaptive_sidebar_collapsed(1_200)


def test_small_shortcut_policy_does_not_capture_normal_typing() -> None:
    assert page_shortcut("n", control=False, shift=False) == "none"
    assert page_shortcut("f", control=False, shift=False) == "none"
    assert page_shortcut("n", control=True, shift=False) == "new"
    assert page_shortcut("f", control=True, shift=False) == "find"
    assert page_shortcut("n", control=True, shift=True) == "none"
    assert page_shortcut("c", control=True, shift=False) == "none"


def test_discovered_models_are_persisted_without_duplicates() -> None:
    database = Database(":memory:")
    save_discovered_models(
        database, ["model-b", " model-a ", "model-b", "", 42]  # type: ignore[list-item]
    )

    assert load_discovered_models(database) == ["model-b", "model-a"]
    assert database.get_setting("llm_discovered_models") == (
        '["model-b","model-a"]'
    )
    database.close()


def test_chat_model_choice_applies_to_next_provider_config() -> None:
    database = Database(":memory:")
    save_settings(database, AppSettings(model="first-model"))
    save_settings(database, AppSettings(model="second-model"))

    assert provider_config(database, NoCredential()).model == "second-model"
    database.close()


def test_generated_note_is_clean_editable_plain_text() -> None:
    result = clean_generated_note(
        "**Summary**\n\n- A clear idea.\n\n\n"
        "## Decisions\n* Keep it simple.\n\n**Next steps**\n- Test it."
    )

    assert result == (
        "Summary\n\n"
        "• A clear idea.\n\n"
        "Decisions\n"
        "• Keep it simple.\n\n"
        "Next steps\n"
        "• Test it."
    )
    assert "**" not in result
    assert "##" not in result
