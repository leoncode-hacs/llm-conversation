"""Home Assistant lifecycle tests for the integration."""

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.leoncode_llm_conversation.const import (
    DEFAULT_PROFILE_OPTIONS,
    DOMAIN,
    SUBENTRY_TYPE_CONVERSATION,
)


def _integration_entities(hass) -> set[str]:
    """Return the conversation entities owned by this integration."""
    registry = er.async_get(hass)
    return {
        state.entity_id
        for state in hass.states.async_all("conversation")
        if (entry := registry.async_get(state.entity_id))
        and entry.platform == DOMAIN
    }


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_profiles_follow_config_subentry_lifecycle(hass) -> None:
    """Profiles are created, updated, and removed with their entities."""
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"name": "Test endpoint", "api_key": "secret", "base_url": "https://example.test/v1"},
        subentries_data=[
            ConfigSubentryData(
                data=DEFAULT_PROFILE_OPTIONS,
                subentry_type=SUBENTRY_TYPE_CONVERSATION,
                title="First profile",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.leoncode_llm_conversation.openai.AsyncOpenAI"
    ) as client:
        client.return_value = object()
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    first_subentry = next(iter(entry.subentries.values()))
    registry = er.async_get(hass)
    first_entity = registry.async_get_entity_id(
        "conversation", DOMAIN, first_subentry.subentry_id
    )
    assert first_entity is not None
    assert hass.states.get(first_entity) is not None

    hass.config_entries.async_add_subentry(
        entry,
        type(first_subentry)(
            data=DEFAULT_PROFILE_OPTIONS,
            subentry_type=SUBENTRY_TYPE_CONVERSATION,
            title="Second profile",
            unique_id=None,
        ),
    )
    await hass.async_block_till_done()
    assert len(_integration_entities(hass)) == 2

    updated = next(
        subentry
        for subentry in entry.subentries.values()
        if subentry.title == "Second profile"
    )
    hass.config_entries.async_update_subentry(entry, updated, title="Renamed profile")
    await hass.async_block_till_done()
    assert any(
        state.name == "Renamed profile"
        for state in hass.states.async_all("conversation")
    )

    hass.config_entries.async_remove_subentry(entry, updated.subentry_id)
    await hass.async_block_till_done()
    assert len(_integration_entities(hass)) == 1

    assert await hass.config_entries.async_unload(entry.entry_id)
