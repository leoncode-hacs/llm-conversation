"""Base entity for LeonCode LLM profiles."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import Entity

from . import LeonCodeConfigEntry
from .const import CONF_MODEL, DEFAULT_MODEL, DOMAIN


class LeonCodeBaseEntity(Entity):
    """Base entity shared by profile platforms."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: LeonCodeConfigEntry, subentry: ConfigSubentry) -> None:
        self.entry = entry
        self.subentry = subentry
        self._attr_unique_id = subentry.subentry_id
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="LeonCode",
            model=subentry.data.get(CONF_MODEL, DEFAULT_MODEL),
            entry_type=dr.DeviceEntryType.SERVICE,
        )
