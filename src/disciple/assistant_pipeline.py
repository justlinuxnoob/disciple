"""Bounded pre-model pipeline shared by the UI and transcript evaluations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from disciple.control import ControlResult
from disciple.db import Database
from disciple.domain_router import DomainRoute, route_domain
from disciple.local_intents import RetryAction, handle_local_intent
from disciple.references import RecentReference
from disciple.routing import (
    ACTION,
    AMBIGUOUS,
    GROUNDED_CHAT,
    RoutedMessage,
    route_message,
)


@dataclass(frozen=True, slots=True)
class PipelineDecision:
    """Everything the application needs before deciding to call a provider."""

    message: str
    route: DomainRoute
    local_result: ControlResult | RetryAction | None = None
    clarification: str = ""
    forced_chat: bool = False
    include_local_data: bool = False

    @property
    def provider_request_necessary(self) -> bool:
        return (
            self.local_result is None
            and not self.clarification
            and self.route.model_request_necessary
        )


def resolve_pre_model_turn(
    database: Database,
    session_id: int,
    raw_message: str,
    *,
    now: datetime,
    references: tuple[RecentReference, ...] = (),
) -> PipelineDecision:
    """Resolve pending and deterministic behavior before domain routing."""
    legacy: RoutedMessage = route_message(raw_message)
    message = legacy.message
    forced_chat = raw_message.lstrip().casefold().startswith("/ask")
    forced_action = raw_message.lstrip().casefold().startswith("/do")

    local_result = None
    if not forced_chat:
        local_result = handle_local_intent(
            database,
            session_id,
            message,
            now=now,
            references=references,
        )
    if local_result is not None:
        route = DomainRoute(
            selected_domain="pending",
            confidence=1.0,
            relevant_local_context=references[:4],
            candidate_actions=(),
            model_request_necessary=False,
        )
        return PipelineDecision(message, route, local_result)

    route = route_domain(message, references=references)
    if forced_chat:
        route = DomainRoute(
            selected_domain="conversation",
            confidence=1.0,
            relevant_local_context=references[:4],
            candidate_actions=(),
            model_request_necessary=True,
        )
    elif forced_action and legacy.allowed_tools:
        route = DomainRoute(
            selected_domain=route.selected_domain,
            confidence=1.0,
            relevant_local_context=references[:4],
            candidate_actions=legacy.allowed_tools[:4],
            model_request_necessary=True,
        )
    elif (
        legacy.route == ACTION
        and legacy.allowed_tools
        and (
            not route.candidate_actions
            and route.confidence < 0.95
            or (
                len(legacy.allowed_tools) > 1
                and set(legacy.allowed_tools)
                == {"create_project", "update_note"}
            )
        )
    ):
        # Preserve mature deterministic extraction while the domain router
        # remains the canonical source of domain and context.
        route = DomainRoute(
            selected_domain=route.selected_domain,
            confidence=max(route.confidence, 0.95),
            relevant_local_context=references[:4],
            candidate_actions=legacy.allowed_tools[:4],
            model_request_necessary=route.model_request_necessary,
        )

    clarification = (
        legacy.clarification if legacy.route == AMBIGUOUS else route.clarification
    )
    return PipelineDecision(
        message=message,
        route=route,
        clarification=clarification,
        forced_chat=forced_chat,
        include_local_data=legacy.route == GROUNDED_CHAT,
    )
