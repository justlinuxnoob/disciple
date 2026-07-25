"""Model-picker filtering against a real Groq discovery result."""

from disciple.settings import chat_capable_models


# Captured from a live, user-initiated Refresh Models call against Groq.
REAL_GROQ_DISCOVERY = [
    "allam-2-7b",
    "canopylabs/orpheus-arabic-saudi",
    "canopylabs/orpheus-v1-english",
    "groq/compound",
    "groq/compound-mini",
    "llama-3.1-8b-instant",
    "llama-3.3-70b-versatile",
    "meta-llama/llama-prompt-guard-2-22m",
    "meta-llama/llama-prompt-guard-2-86m",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-safeguard-20b",
    "qwen/qwen3.6-27b",
    "whisper-large-v3",
    "whisper-large-v3-turbo",
]


def test_incompatible_models_are_excluded() -> None:
    kept = chat_capable_models(REAL_GROQ_DISCOVERY)
    assert kept == [
        "allam-2-7b",
        "groq/compound",
        "groq/compound-mini",
        "llama-3.1-8b-instant",
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "qwen/qwen3.6-27b",
    ]


def test_transcription_and_guard_models_are_dropped() -> None:
    kept = chat_capable_models(REAL_GROQ_DISCOVERY)
    for model in kept:
        for marker in ("whisper", "guard", "orpheus"):
            assert marker not in model


def test_custom_manual_models_pass_through_unfiltered_list() -> None:
    # Manual entries never pass through the filter; the picker always
    # shows the currently configured model first. The filter itself
    # keeps ordinary custom ids.
    assert chat_capable_models(["my-local-llama", "mixtral-8x7b"]) == [
        "my-local-llama",
        "mixtral-8x7b",
    ]
