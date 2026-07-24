"""Small, in-memory, one-shot undo operations for reversible local changes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from disciple.db import Database


class UndoUnavailable(RuntimeError):
    """Raised when a short-lived action can no longer be undone."""


@dataclass(slots=True)
class UndoAction:
    """An exact inverse captured from committed application state."""

    description: str
    _inverse: Callable[[Database], None] = field(repr=False)
    _used: bool = False

    @property
    def available(self) -> bool:
        return not self._used

    def apply(self, database: Database) -> str:
        if self._used:
            raise UndoUnavailable("This change has already been undone.")
        self._inverse(database)
        self._used = True
        return f"Undid {self.description}."


class UndoManager:
    """Tracks the latest reversible action without creating an audit system."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self.latest: UndoAction | None = None

    def publish(self, action: UndoAction) -> UndoAction:
        self.latest = action
        return action

    def undo(self, action: UndoAction) -> str:
        message = action.apply(self.database)
        if self.latest is action:
            self.latest = None
        return message

    def undo_latest(self) -> str:
        if self.latest is None or not self.latest.available:
            raise UndoUnavailable("There is no recent change to undo.")
        return self.undo(self.latest)
