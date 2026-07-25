"""Non-secret application settings and environment precedence."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dataclasses import dataclass as _dataclass

from disciple.credentials import CredentialStore, default_credential_store
from disciple.db import Database
from disciple.prompts import (
    DEFAULT_CONVERSATION_STYLE,
    DEFAULT_ORGANIZER_BEHAVIOR,
    DEFAULT_PERSONAL_PREFERENCE,
    RESPONSE_LENGTHS,
)
from disciple.provider import DEFAULT_BASE_URL, DEFAULT_MODEL, ProviderConfig


@dataclass(frozen=True, slots=True)
class AppSettings:
    provider_type: str = "groq"
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timezone: str = ""
    response_length: str = "normal"
    appearance: str = "system"


def load_settings(database: Database) -> AppSettings:
    return AppSettings(
        provider_type=database.get_setting("llm_provider", "groq") or "groq",
        base_url=database.get_setting("llm_base_url", DEFAULT_BASE_URL)
        or DEFAULT_BASE_URL,
        model=database.get_setting("llm_model", DEFAULT_MODEL) or DEFAULT_MODEL,
        timezone=database.get_setting("timezone", "") or "",
        response_length=database.get_setting("response_length", "normal")
        or "normal",
        appearance=database.get_setting("appearance", "system") or "system",
    )


def save_settings(database: Database, settings: AppSettings) -> None:
    validate_settings(settings)
    database.set_setting("llm_provider", settings.provider_type)
    database.set_setting("llm_base_url", settings.base_url.strip())
    database.set_setting("llm_model", settings.model.strip())
    database.set_setting("timezone", settings.timezone.strip())
    database.set_setting("response_length", settings.response_length)
    database.set_setting("appearance", settings.appearance)


@_dataclass(frozen=True, slots=True)
class PromptSections:
    """User-editable assistant instructions with factory defaults."""

    conversation_style: str = DEFAULT_CONVERSATION_STYLE
    organizer_behavior: str = DEFAULT_ORGANIZER_BEHAVIOR
    personal_preference: str = DEFAULT_PERSONAL_PREFERENCE


_PROMPT_KEYS = {
    "conversation_style": (
        "prompt_conversation_style", DEFAULT_CONVERSATION_STYLE
    ),
    "organizer_behavior": (
        "prompt_organizer_behavior", DEFAULT_ORGANIZER_BEHAVIOR
    ),
    "personal_preference": (
        "prompt_personal_preference", DEFAULT_PERSONAL_PREFERENCE
    ),
}


def load_prompt_sections(database: Database) -> PromptSections:
    values: dict[str, str] = {}
    for field, (key, default) in _PROMPT_KEYS.items():
        stored = database.get_setting(key)
        if stored is None or (field != "personal_preference" and not stored.strip()):
            stored = default
        values[field] = stored
    return PromptSections(**values)


def save_prompt_sections(database: Database, sections: PromptSections) -> None:
    if not sections.conversation_style.strip():
        raise ValueError("Conversation style cannot be empty.")
    if not sections.organizer_behavior.strip():
        raise ValueError("Organizer behavior cannot be empty.")
    for field, (key, _default) in _PROMPT_KEYS.items():
        database.set_setting(key, getattr(sections, field))


def load_discovered_models(database: Database) -> list[str]:
    """Return model IDs from the last user-requested discovery."""
    raw = database.get_setting("llm_discovered_models", "[]") or "[]"
    try:
        values = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return _clean_model_ids(values)


def save_discovered_models(database: Database, models: list[str]) -> None:
    """Persist non-secret provider metadata for the Chat model picker."""
    database.set_setting(
        "llm_discovered_models",
        json.dumps(_clean_model_ids(models), separators=(",", ":")),
    )


_NON_CHAT_MODEL_MARKERS = (
    "whisper",
    "orpheus",
    "tts",
    "audio",
    "speech",
    "guard",
    "embed",
    "moderation",
    "rerank",
    "transcri",
)
# Provider retirement dates are only listed here once verified from the
# provider's own documentation. Disciple never hides a model the provider
# still lists; an entry here only adds an advisory tooltip.
_MODEL_SHUTDOWNS: dict[str, date] = {}


def chat_capable_models(
    models: list[str], *, on_date: date | None = None
) -> list[str]:
    """Drop discovered models that cannot serve text chat requests."""
    return [
        model
        for model in models
        if not any(
            marker in model.lower() for marker in _NON_CHAT_MODEL_MARKERS
        )
    ]


def model_deprecation_warning(
    model: str, *, on_date: date | None = None
) -> str:
    """Return an advisory note for a model with a verified retirement date."""
    shutdown = _MODEL_SHUTDOWNS.get(model.casefold())
    if shutdown is None:
        return ""
    today = on_date or date.today()
    if today >= shutdown:
        return (
            f"{model} was retired by the provider on "
            f"{shutdown.isoformat()}. Choose another model."
        )
    return f"{model} is scheduled to retire on {shutdown.isoformat()}."


def _clean_model_ids(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        model = value.strip()
        if model and model not in result:
            result.append(model)
    return result[:200]


def validate_settings(settings: AppSettings) -> None:
    if settings.provider_type not in {"groq", "custom"}:
        raise ValueError("Provider must be Groq or Custom OpenAI-compatible.")
    parsed = urlparse(settings.base_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Base URL must be a complete HTTP or HTTPS URL.")
    if not settings.model.strip():
        raise ValueError("Model name is required.")
    if settings.timezone.strip():
        try:
            ZoneInfo(settings.timezone.strip())
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Timezone must be a known IANA timezone.") from exc
    if settings.response_length not in RESPONSE_LENGTHS:
        raise ValueError("Response length must be concise, normal, or detailed.")
    if settings.appearance not in {"system", "light", "dark"}:
        raise ValueError("Appearance must follow system, light, or dark.")


def provider_config(
    database: Database,
    credentials: CredentialStore | None = None,
) -> ProviderConfig:
    saved = load_settings(database)
    store = credentials or default_credential_store()
    overrides: list[str] = []

    base_url = saved.base_url
    provider_type = saved.provider_type
    if value := os.environ.get("DISCIPLE_LLM_BASE_URL", "").strip():
        base_url = value
        provider_type = "custom"
        overrides.append("DISCIPLE_LLM_BASE_URL")

    model = saved.model
    if value := os.environ.get("DISCIPLE_LLM_MODEL", "").strip():
        model = value
        overrides.append("DISCIPLE_LLM_MODEL")
    elif value := os.environ.get("GROQ_MODEL", "").strip():
        model = value
        overrides.append("GROQ_MODEL")

    credential_error: str | None = None
    if value := os.environ.get("DISCIPLE_LLM_API_KEY", "").strip():
        api_key = value
        credential_source = "environment"
        overrides.append("DISCIPLE_LLM_API_KEY")
    elif value := os.environ.get("GROQ_API_KEY", "").strip():
        api_key = value
        credential_source = "environment"
        provider_type = "groq"
        if "DISCIPLE_LLM_BASE_URL" not in overrides:
            base_url = DEFAULT_BASE_URL
        overrides.append("GROQ_API_KEY")
    else:
        credential = store.resolve()
        api_key = credential.key
        credential_source = credential.source
        credential_error = credential.error

    return ProviderConfig(
        base_url=base_url.strip(),
        api_key=api_key,
        model=model.strip(),
        provider_type=provider_type,
        credential_source=credential_source,
        environment_overrides=tuple(overrides),
        credential_error=credential_error,
    )


def provider_config_for_settings(
    database: Database,
    candidate: AppSettings,
    credentials: CredentialStore,
    entered_key: str = "",
) -> ProviderConfig:
    """Resolve unsaved form values while preserving environment precedence."""
    validate_settings(candidate)
    effective = provider_config(database, credentials)
    overrides = set(effective.environment_overrides)
    base_url = (
        effective.base_url
        if "DISCIPLE_LLM_BASE_URL" in overrides
        or "GROQ_API_KEY" in overrides
        else candidate.base_url.strip()
    )
    model = (
        effective.model
        if {"DISCIPLE_LLM_MODEL", "GROQ_MODEL"} & overrides
        else candidate.model.strip()
    )
    api_key = (
        effective.api_key
        if {"DISCIPLE_LLM_API_KEY", "GROQ_API_KEY"} & overrides
        else entered_key.strip() or effective.api_key
    )
    provider_type = (
        effective.provider_type
        if {"DISCIPLE_LLM_BASE_URL", "GROQ_API_KEY"} & overrides
        else candidate.provider_type
    )
    return ProviderConfig(
        base_url=base_url,
        api_key=api_key,
        model=model,
        provider_type=provider_type,
        credential_source=(
            effective.credential_source
            if not entered_key.strip()
            or {"DISCIPLE_LLM_API_KEY", "GROQ_API_KEY"} & overrides
            else "form"
        ),
        environment_overrides=effective.environment_overrides,
        credential_error=effective.credential_error,
    )


def configured_timezone_name(database: Database) -> str:
    return os.environ.get(
        "DISCIPLE_TIMEZONE", load_settings(database).timezone
    ).strip()
