"""Best-effort OpenAI-compatible model catalog support."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import openai


@dataclass(frozen=True, slots=True)
class ModelCapabilities:
    """Portable capabilities derived from one provider catalog row."""

    model_id: str
    display_name: str
    supports_temperature: bool | None = None
    supports_reasoning: bool | None = None
    reasoning_efforts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ModelCatalog:
    """Provider model catalog indexed by exact model ID."""

    models: dict[str, ModelCapabilities]

    def get(self, model_id: str) -> ModelCapabilities | None:
        """Return capabilities for an exact model ID."""
        return self.models.get(model_id)


def _boolean(value: Any) -> bool | None:
    """Return a strict boolean capability or unknown."""
    return value if isinstance(value, bool) else None


def _string_values(value: Any) -> tuple[str, ...]:
    """Return normalized, unique string values from a catalog field."""
    if not isinstance(value, list):
        return ()
    return tuple(
        dict.fromkeys(
            item.strip().lower()
            for item in value
            if isinstance(item, str) and item.strip()
        )
    )


def parse_model_catalog(items: list[dict[str, Any]]) -> ModelCatalog:
    """Parse standard and OmniRoute-enriched OpenAI model rows."""
    models: dict[str, ModelCapabilities] = {}
    for item in items:
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id:
            continue
        capabilities = item.get("capabilities")
        if not isinstance(capabilities, dict):
            capabilities = {}
        efforts = (
            _string_values(capabilities.get("effort_tiers"))
            or _string_values(item.get("supportsReasoningEffort"))
            or _string_values(item.get("supportedReasoningEfforts"))
            or _string_values(item.get("supports_reasoning_effort"))
        )
        supports_reasoning = _boolean(capabilities.get("reasoning"))
        if supports_reasoning is None and efforts:
            supports_reasoning = True
        display_name = item.get("name")
        if not isinstance(display_name, str) or not display_name.strip():
            display_name = model_id
        models[model_id] = ModelCapabilities(
            model_id=model_id,
            display_name=display_name,
            supports_temperature=_boolean(capabilities.get("temperature")),
            supports_reasoning=supports_reasoning,
            reasoning_efforts=efforts,
        )
    return ModelCatalog(models)


async def async_load_model_catalog(client: openai.AsyncOpenAI) -> ModelCatalog:
    """Load the provider model catalog without requiring provider-specific APIs."""
    page = await client.models.list(timeout=10.0)
    return parse_model_catalog([model.model_dump() for model in page.data])
