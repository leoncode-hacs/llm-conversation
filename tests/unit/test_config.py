"""Tests for endpoint URL handling."""

import pytest
import voluptuous as vol

from custom_components.leoncode_llm_conversation.config_flow import normalize_base_url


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
