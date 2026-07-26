"""Privacy-bounded behavior metrics for routing and provider efficiency."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass


_LOGGER = logging.getLogger("disciple.ai_behavior")


@dataclass(frozen=True, slots=True)
class BehaviorMetric:
    mode_selected: str
    action_selected: str
    tools_exposed: int
    prompt_character_count: int
    completion_character_count: int
    provider_request_count: int
    category: str
    system_prompt_character_count: int = 0
    conversation_history_character_count: int = 0
    context_character_count: int = 0
    schema_character_count: int = 0
    repair_attempt_count: int = 0


def record_behavior_metric(metric: BehaviorMetric) -> None:
    """Record counts and categories only—never prompts, replies, or secrets."""
    _LOGGER.info("ai_behavior %s", asdict(metric))
