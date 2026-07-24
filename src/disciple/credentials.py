"""Saved provider credentials through Linux Secret Service only."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


SERVICE_NAME = "io.github.disciple.Disciple"
ACCOUNT_NAME = "llm-api-key"


class KeyringBackend(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> None: ...


class CredentialError(RuntimeError):
    """Linux Secret Service could not complete a credential operation."""


@dataclass(frozen=True, slots=True)
class CredentialResult:
    key: str = field(repr=False)
    source: str
    error: str | None = None

    @property
    def available(self) -> bool:
        return bool(self.key)


class CredentialStore:
    """Wrap keyring and retain an explicitly chosen session-only key."""

    def __init__(self, backend: KeyringBackend | None = None) -> None:
        self._session_key = ""
        self._import_error: str | None = None
        if backend is not None:
            self._backend = backend
            return
        try:
            import keyring
        except ImportError:
            self._backend = None
            self._import_error = (
                "Python keyring support is not installed. Install the Fedora "
                "python3-keyring package to use Linux Secret Service."
            )
        else:
            self._backend = keyring

    def resolve(self) -> CredentialResult:
        if self._session_key:
            return CredentialResult(self._session_key, "session")
        if self._backend is None:
            return CredentialResult("", "none", self._import_error)
        try:
            key = self._backend.get_password(SERVICE_NAME, ACCOUNT_NAME) or ""
        except Exception as exc:
            return CredentialResult("", "none", _safe_keyring_error(exc))
        return CredentialResult(key, "keyring" if key else "none")

    def save(self, key: str, *, session_only: bool = False) -> None:
        clean_key = key.strip()
        if not clean_key:
            raise ValueError("API key is required.")
        if session_only:
            self._session_key = clean_key
            return
        if self._backend is None:
            raise CredentialError(
                self._import_error or "Linux Secret Service is unavailable."
            )
        try:
            self._backend.set_password(SERVICE_NAME, ACCOUNT_NAME, clean_key)
        except Exception as exc:
            raise CredentialError(_safe_keyring_error(exc)) from exc
        self._session_key = ""

    def clear(self) -> None:
        had_session_key = bool(self._session_key)
        self._session_key = ""
        if self._backend is None:
            if self._import_error and not had_session_key:
                raise CredentialError(self._import_error)
            return
        try:
            existing = self._backend.get_password(SERVICE_NAME, ACCOUNT_NAME)
            if existing is not None:
                self._backend.delete_password(SERVICE_NAME, ACCOUNT_NAME)
        except Exception as exc:
            if had_session_key:
                return
            raise CredentialError(_safe_keyring_error(exc)) from exc


def _safe_keyring_error(exc: Exception) -> str:
    name = type(exc).__name__
    if name in {"NoKeyringError", "InitError"}:
        return (
            "Linux Secret Service is unavailable. Ensure a Secret Service "
            "provider such as GNOME Keyring is installed and unlocked."
        )
    return (
        "Linux Secret Service could not access Disciple's credential "
        f"({name})."
    )


_DEFAULT_STORE: CredentialStore | None = None


def default_credential_store() -> CredentialStore:
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = CredentialStore()
    return _DEFAULT_STORE
