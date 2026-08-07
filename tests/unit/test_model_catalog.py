"""Tests for provider model catalog capability discovery."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.leoncode_llm_conversation.model_catalog import (
    async_load_model_catalog,
    parse_model_catalog,
)


def test_parse_omniroute_model_capabilities() -> None:
    """OmniRoute enrichment is mapped to portable profile capabilities."""
    catalog = parse_model_catalog(
        [
            {
                "id": "codex/gpt-5.6-luna",
                "name": "GPT-5.6 Luna",
                "capabilities": {
                    "reasoning": True,
                    "temperature": False,
                    "effort_tiers": ["low", "medium", "high", "xhigh", "max"],
                },
            }
        ]
    )

    model = catalog.get("codex/gpt-5.6-luna")
    assert model is not None
    assert model.display_name == "GPT-5.6 Luna"
    assert model.supports_temperature is False
    assert model.supports_reasoning is True
    assert model.reasoning_efforts == ("low", "medium", "high", "xhigh", "max")


def test_standard_catalog_keeps_unknown_capabilities() -> None:
    """Plain OpenAI-compatible rows remain selectable without assumptions."""
    catalog = parse_model_catalog([{"id": "custom-model"}])

    model = catalog.get("custom-model")
    assert model is not None
    assert model.display_name == "custom-model"
    assert model.supports_temperature is None
    assert model.supports_reasoning is None


async def test_async_load_model_catalog() -> None:
    """The OpenAI client list endpoint is converted without extra requests."""
    models = AsyncMock(
        return_value=SimpleNamespace(
            data=[
                SimpleNamespace(
                    model_dump=lambda: {
                        "id": "reasoning-model",
                        "capabilities": {"reasoning": True},
                    }
                )
            ]
        )
    )
    client = SimpleNamespace(models=SimpleNamespace(list=models))

    catalog = await async_load_model_catalog(client)

    assert catalog.get("reasoning-model").supports_reasoning is True
    models.assert_awaited_once_with(timeout=10.0)
