"""The LeonCode LLM Conversation integration."""

from __future__ import annotations

from dataclasses import dataclass

import openai
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.httpx_client import get_async_client

from .confirmation import ConfirmationStore
from .const import CONF_BASE_URL, DATA_CONFIRMATION_STORE
from .model_catalog import ModelCatalog, async_load_model_catalog


@dataclass(slots=True)
class RuntimeData:
    """Runtime data shared by all profiles of one endpoint."""

    client: openai.AsyncOpenAI
    model_catalog: ModelCatalog | None = None


type LeonCodeConfigEntry = ConfigEntry[RuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: LeonCodeConfigEntry) -> bool:
    """Set up an endpoint config entry."""
    try:
        client = openai.AsyncOpenAI(
            api_key=entry.data[CONF_API_KEY],
            base_url=entry.data[CONF_BASE_URL],
            http_client=get_async_client(hass),
        )
        try:
            model_catalog = await async_load_model_catalog(client)
        except Exception:
            # Model discovery is optional. Providers are allowed to omit or
            # restrict /models, and that must not prevent integration setup.
            model_catalog = None
        entry.runtime_data = RuntimeData(client=client, model_catalog=model_catalog)
    except Exception as err:
        raise ConfigEntryNotReady("Could not initialize API client") from err

    hass.data.setdefault(DATA_CONFIRMATION_STORE, ConfirmationStore())
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.CONVERSATION])
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: LeonCodeConfigEntry) -> None:
    """Reload profiles when endpoint or subentry data changes."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: LeonCodeConfigEntry) -> bool:
    """Unload an endpoint config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(
        entry, [Platform.CONVERSATION]
    )
    if unloaded:
        store: ConfirmationStore | None = hass.data.get(DATA_CONFIRMATION_STORE)
        if store is not None:
            store.clear_profile_entry(entry.entry_id)
    return unloaded
