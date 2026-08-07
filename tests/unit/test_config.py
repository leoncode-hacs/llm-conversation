"""Tests for endpoint URL handling."""

import pytest
import voluptuous as vol

from custom_components.leoncode_llm_conversation.config_flow import (
    _normalize_integer_profile_options,
    normalize_base_url,
)
from custom_components.leoncode_llm_conversation.const import (
    CONF_MAX_TOKENS,
    CONF_MAX_TOOL_ITERATIONS,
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
