"""Small model capability profiles used only for Disciple control requests."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class ModelCapabilityProfile:
    native_tool_calling: bool = False
    strict_json_schema: bool = False
    json_mode: bool = True
    streaming: bool = True
    reliable_parallel_tools: bool = False
    maximum_recommended_tools: int = 4
    preferred_control_mode: str = "json"

    def __post_init__(self) -> None:
        if not 1 <= self.maximum_recommended_tools <= 8:
            raise ValueError("Recommended tool count must be between 1 and 8.")
        if self.preferred_control_mode not in {"native_tools", "json"}:
            raise ValueError("Control mode must be native_tools or json.")


_KNOWN_MODELS = {
    "openai/gpt-oss-20b": ModelCapabilityProfile(
        native_tool_calling=True,
        strict_json_schema=True,
        json_mode=True,
        streaming=True,
        maximum_recommended_tools=4,
        preferred_control_mode="native_tools",
    ),
    "openai/gpt-oss-120b": ModelCapabilityProfile(
        native_tool_calling=True,
        strict_json_schema=True,
        json_mode=True,
        streaming=True,
        maximum_recommended_tools=4,
        preferred_control_mode="native_tools",
    ),
    "llama-3.1-8b-instant": ModelCapabilityProfile(
        native_tool_calling=True,
        strict_json_schema=False,
        json_mode=True,
        streaming=True,
        maximum_recommended_tools=3,
        preferred_control_mode="native_tools",
    ),
    "groq/compound": ModelCapabilityProfile(
        native_tool_calling=False,
        strict_json_schema=False,
        json_mode=True,
        streaming=True,
        maximum_recommended_tools=3,
        preferred_control_mode="json",
    ),
    "groq/compound-mini": ModelCapabilityProfile(
        native_tool_calling=False,
        strict_json_schema=False,
        json_mode=True,
        streaming=True,
        maximum_recommended_tools=3,
        preferred_control_mode="json",
    ),
}


def model_capability_profile(
    model_id: str,
    metadata: Mapping[str, Any] | None = None,
) -> ModelCapabilityProfile:
    """Combine conservative model defaults with provider-supplied metadata."""
    profile = _KNOWN_MODELS.get(
        model_id.casefold(), ModelCapabilityProfile()
    )
    if not metadata:
        return profile

    supported = {
        str(item).casefold()
        for item in metadata.get("supported_parameters", ())
        if isinstance(item, str)
    }
    capabilities = metadata.get("capabilities", {})
    if not isinstance(capabilities, Mapping):
        capabilities = {}

    native = bool(
        capabilities.get(
            "native_tool_calling",
            "tools" in supported or profile.native_tool_calling,
        )
    )
    strict = bool(
        capabilities.get(
            "strict_json_schema",
            "response_format" in supported and profile.strict_json_schema,
        )
    )
    json_mode = bool(
        capabilities.get(
            "json_mode",
            "response_format" in supported or profile.json_mode,
        )
    )
    streaming = bool(capabilities.get("streaming", profile.streaming))
    parallel = bool(
        capabilities.get(
            "reliable_parallel_tools", profile.reliable_parallel_tools
        )
    )
    maximum = capabilities.get(
        "maximum_recommended_tools", profile.maximum_recommended_tools
    )
    try:
        maximum = max(1, min(8, int(maximum)))
    except (TypeError, ValueError):
        maximum = profile.maximum_recommended_tools
    preferred = "native_tools" if native else "json"
    return replace(
        profile,
        native_tool_calling=native,
        strict_json_schema=strict,
        json_mode=json_mode,
        streaming=streaming,
        reliable_parallel_tools=parallel,
        maximum_recommended_tools=maximum,
        preferred_control_mode=preferred,
    )

