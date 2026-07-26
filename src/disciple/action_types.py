"""Canonical provider-neutral action calls and application results."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any


ACTION_SOURCES = frozenset(
    {
        "local_deterministic",
        "pending_continuation",
        "pending_proposal",
        "model_native_tool",
        "model_json",
        "workflow",
        "legacy_adapter",
    }
)
VALIDATION_STATUSES = frozenset({"unvalidated", "validated", "rejected"})


@dataclass(frozen=True, slots=True)
class ActionCall:
    """One action candidate, regardless of where it originated."""

    action_name: str
    arguments: dict[str, Any]
    source: str = "local_deterministic"
    confidence: float = 1.0
    originating_message_id: int | None = None
    relevant_record_ids: tuple[int, ...] = ()
    requires_confirmation: bool = False
    validation_status: str = "unvalidated"
    validation_errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.action_name.strip():
            raise ValueError("ActionCall requires an action name.")
        if self.source not in ACTION_SOURCES:
            raise ValueError(f"Unsupported ActionCall source: {self.source}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("ActionCall confidence must be between 0 and 1.")
        if self.validation_status not in VALIDATION_STATUSES:
            raise ValueError(
                f"Unsupported validation status: {self.validation_status}"
            )
        if any(record_id <= 0 for record_id in self.relevant_record_ids):
            raise ValueError("Relevant record IDs must be positive.")

    @property
    def tool(self) -> str:
        """Compatibility name used by the pre-1.1.5 control API."""
        return self.action_name

    @property
    def validated(self) -> bool:
        return self.validation_status == "validated"

    def mark_validated(
        self,
        *,
        arguments: dict[str, Any] | None = None,
        relevant_record_ids: tuple[int, ...] | None = None,
        requires_confirmation: bool | None = None,
    ) -> ActionCall:
        return replace(
            self,
            arguments=dict(arguments if arguments is not None else self.arguments),
            relevant_record_ids=(
                self.relevant_record_ids
                if relevant_record_ids is None
                else tuple(relevant_record_ids)
            ),
            requires_confirmation=(
                self.requires_confirmation
                if requires_confirmation is None
                else requires_confirmation
            ),
            validation_status="validated",
            validation_errors=(),
        )

    def reject(self, *errors: str) -> ActionCall:
        return replace(
            self,
            validation_status="rejected",
            validation_errors=tuple(error for error in errors if error),
        )


@dataclass(frozen=True, slots=True)
class ActionResult:
    """Database-grounded result produced only by Disciple's executor."""

    action_name: str
    committed: bool
    affected_record_ids: tuple[int, ...] = ()
    previous_state: Any = field(default=None, repr=False)
    visible_message: str = ""
    undo_operation: Any = field(default=None, repr=False)
    refresh_domains: tuple[str, ...] = ()
    failure_category: str = ""
    pending_action: Any = field(default=None, repr=False)
    compact_result: str = ""

    def __post_init__(self) -> None:
        if not self.action_name.strip():
            raise ValueError("ActionResult requires an action name.")
        if any(record_id <= 0 for record_id in self.affected_record_ids):
            raise ValueError("Affected record IDs must be positive.")
        if self.committed and self.failure_category:
            raise ValueError("A committed result cannot also be a failure.")
        if self.committed and not self.visible_message.strip():
            raise ValueError("A committed result requires a visible message.")

    @property
    def undo_available(self) -> bool:
        return self.undo_operation is not None

