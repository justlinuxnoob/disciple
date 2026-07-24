from __future__ import annotations

from disciple.appearance import DARK_PALETTE, LIGHT_PALETTE, css_palette
from disciple.chat_format import readable_markdown
from disciple.routing import ACTION, CHAT, route_message


def test_long_unbroken_chat_text_is_preserved_for_character_wrapping() -> None:
    value = "x" * 2_000
    assert readable_markdown(value) == value


def test_common_markdown_is_readable_without_rendering_raw_markers() -> None:
    rendered = readable_markdown(
        "# Plan\n- **First** step\n- Read [Disciple](https://example.test)\n"
        "```json\n{\"hidden\": false}\n```"
    )
    assert rendered.startswith("Plan\n• First step")
    assert "Disciple (https://example.test)" in rendered
    assert "```" not in rendered


def test_warm_light_and_dark_palettes_define_every_semantic_color() -> None:
    assert LIGHT_PALETTE.keys() == DARK_PALETTE.keys()
    assert LIGHT_PALETTE["text"] != DARK_PALETTE["text"]
    assert LIGHT_PALETTE["surface"] != DARK_PALETTE["surface"]
    for name in LIGHT_PALETTE:
        assert f"@define-color disciple_{name}" in css_palette(dark=False)
        assert f"@define-color disciple_{name}" in css_palette(dark=True)


def test_router_limits_actions_to_the_requested_entity() -> None:
    habit = route_message("Create Reading as a daily habit.")
    note = route_message("Create a note titled Ideas.")
    discussion = route_message("Help me plan my week.")

    assert habit.route == ACTION
    assert habit.allowed_tools == ("create_habit",)
    assert note.route == ACTION
    assert note.allowed_tools == ("create_note",)
    assert discussion.route == CHAT
