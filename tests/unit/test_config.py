"""Tests for endpoint URL handling."""

from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.helpers import area_registry as ar

from custom_components.leoncode_llm_conversation.config_flow import (
    _async_normalize_device_locations,
    _async_normalize_persons,
    _normalize_integer_profile_options,
    normalize_base_url,
)
from custom_components.leoncode_llm_conversation.const import (
    CONF_AREA_ID,
    CONF_DEVICE_LOCATIONS,
    CONF_MAX_TOKENS,
    CONF_MAX_TOOL_ITERATIONS,
    CONF_PERSON_NAME,
    CONF_PERSONS,
    CONF_USER_ID,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.test/v1/", "https://example.test/v1"),
        ("http://localhost:1234/", "http://localhost:1234"),
        ("https://gateway.test/custom", "https://gateway.test/custom"),
    ],
)
def test_normalize_base_url(value: str, expected: str) -> None:
    """The path is retained and only trailing slashes are removed."""
    assert normalize_base_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "ftp://example.test/v1",
        "example.test/v1",
        "https://user:password@example.test/v1",
        "https://example.test/v1?secret=yes",
    ],
)
def test_invalid_base_url(value: str) -> None:
    """Unsafe or incomplete URLs are rejected."""
    with pytest.raises(vol.Invalid):
        normalize_base_url(value)


def test_integer_profile_options_are_stored_as_integers() -> None:
    """Integer NumberSelector values are canonicalized before saving."""
    data = {CONF_MAX_TOKENS: 1000.0, CONF_MAX_TOOL_ITERATIONS: 10.0}

    _normalize_integer_profile_options(data)

    assert data == {CONF_MAX_TOKENS: 1000, CONF_MAX_TOOL_ITERATIONS: 10}
    assert all(isinstance(value, int) for value in data.values())


async def test_person_options_are_normalized(hass) -> None:
    """Configured people keep a model name and optional valid area."""
    area = ar.async_get(hass).async_create("Jan's Zimmer")
    hass.auth.async_get_users = AsyncMock(
        return_value=[type("User", (), {"id": "jan-user"})()]
    )
    data = {
        CONF_PERSONS: [
            {
                CONF_USER_ID: " jan-user ",
                CONF_PERSON_NAME: " Jan ",
                CONF_AREA_ID: area.id,
            }
        ]
    }

    await _async_normalize_persons(hass, data)

    assert data[CONF_PERSONS] == [
        {
            CONF_USER_ID: "jan-user",
            CONF_PERSON_NAME: "Jan",
            CONF_AREA_ID: area.id,
        }
    ]


async def test_person_area_is_optional(hass) -> None:
    """A valid person can be stored without a personal area."""
    hass.auth.async_get_users = AsyncMock(
        return_value=[type("User", (), {"id": "anna-user"})()]
    )
    data = {
        CONF_PERSONS: [
            {
                CONF_USER_ID: "anna-user",
                CONF_PERSON_NAME: "Anna",
                CONF_AREA_ID: None,
            }
        ]
    }

    await _async_normalize_persons(hass, data)

    assert data[CONF_PERSONS] == [
        {CONF_USER_ID: "anna-user", CONF_PERSON_NAME: "Anna"}
    ]


async def test_duplicate_person_user_is_rejected(hass) -> None:
    """One Home Assistant account cannot represent two configured people."""
    hass.auth.async_get_users = AsyncMock(
        return_value=[type("User", (), {"id": "jan-user"})()]
    )
    data = {
        CONF_PERSONS: [
            {CONF_USER_ID: "jan-user", CONF_PERSON_NAME: "Jan"},
            {CONF_USER_ID: "jan-user", CONF_PERSON_NAME: "Jemand anderes"},
        ]
    }

    with pytest.raises(vol.Invalid):
        await _async_normalize_persons(hass, data)


async def test_device_location_options_are_normalized(hass) -> None:
    """A technical account can carry a fixed area without a person name."""
    area = ar.async_get(hass).async_create("Küche")
    hass.auth.async_get_users = AsyncMock(
        return_value=[type("User", (), {"id": "kuechetablet"})()]
    )
    data = {
        CONF_PERSONS: [],
        CONF_DEVICE_LOCATIONS: [
            {CONF_USER_ID: " kuechetablet ", CONF_AREA_ID: area.id}
        ],
    }

    await _async_normalize_device_locations(hass, data)

    assert data[CONF_DEVICE_LOCATIONS] == [
        {CONF_USER_ID: "kuechetablet", CONF_AREA_ID: area.id}
    ]


async def test_device_location_requires_valid_area(hass) -> None:
    """A location mapping without an existing area is rejected."""
    hass.auth.async_get_users = AsyncMock(
        return_value=[type("User", (), {"id": "tablet"})()]
    )
    data = {
        CONF_PERSONS: [],
        CONF_DEVICE_LOCATIONS: [
            {CONF_USER_ID: "tablet", CONF_AREA_ID: "missing-area"}
        ],
    }

    with pytest.raises(vol.Invalid):
        await _async_normalize_device_locations(hass, data)


async def test_user_cannot_be_person_and_device_location(hass) -> None:
    """One account cannot provide conflicting personal and device context."""
    area = ar.async_get(hass).async_create("Küche")
    hass.auth.async_get_users = AsyncMock(
        return_value=[type("User", (), {"id": "jan-user"})()]
    )
    data = {
        CONF_PERSONS: [
            {CONF_USER_ID: "jan-user", CONF_PERSON_NAME: "Jan"}
        ],
        CONF_DEVICE_LOCATIONS: [
            {CONF_USER_ID: "jan-user", CONF_AREA_ID: area.id}
        ],
    }

    with pytest.raises(vol.Invalid):
        await _async_normalize_device_locations(hass, data)
