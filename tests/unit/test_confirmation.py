"""Tests for confirmation binding and one-time use."""

from unittest.mock import patch

from homeassistant.core import Context

from custom_components.leoncode_llm_conversation.confirmation import ConfirmationStore


def test_confirmation_is_bound_and_single_use() -> None:
    """A failed binding check must not consume the action."""
    store = ConfirmationStore()
    context = Context(user_id="user-1")
    action = store.create(
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        context=context,
        domain="light",
        service="turn_on",
        service_data={"entity_id": "light.kitchen"},
    )

    assert (
        store.consume(
            action.token,
            entry_id="entry",
            profile_id="profile",
            conversation_id="other",
            context=context,
        )
        is None
    )
    assert store.consume(
        action.token,
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        context=context,
    ) == action
    assert (
        store.consume(
            action.token,
            entry_id="entry",
            profile_id="profile",
            conversation_id="conversation",
            context=context,
        )
        is None
    )


def test_confirmation_expires() -> None:
    """Expired actions are unavailable."""
    store = ConfirmationStore()
    with patch(
        "custom_components.leoncode_llm_conversation.confirmation.monotonic",
        return_value=100.0,
    ):
        store.create(
            entry_id="entry",
            profile_id="profile",
            conversation_id="conversation",
            context=None,
            domain="notify",
            service="send_message",
            service_data={"message": "Hello"},
        )
    with patch(
        "custom_components.leoncode_llm_conversation.confirmation.monotonic",
        return_value=221.0,
    ):
        assert (
            store.get(
                entry_id="entry",
                profile_id="profile",
                conversation_id="conversation",
                context=None,
            )
            is None
        )
