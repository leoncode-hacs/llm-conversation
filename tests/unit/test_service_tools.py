"""Tests for service allowlist validation and confirmation tool exposure."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError

from custom_components.leoncode_llm_conversation.confirmation import ConfirmationStore
from custom_components.leoncode_llm_conversation.const import (
    CANCEL_TOOL_NAME,
    CONFIRMATION_TOOL_NAME,
)
from custom_components.leoncode_llm_conversation.service_tools import (
    CombinedAPI,
    ConfirmPendingActionTool,
    ServiceRule,
    ServiceTool,
    classify_confirmation,
    validate_service_rules,
)


class Services:
    """Minimal service registry for validation tests."""

    @staticmethod
    def has_service(domain: str, service: str) -> bool:
        return (domain, service) == ("light", "turn_on")


class ServiceRegistry(Services):
    """Service registry exposing a permissive handler schema."""

    @staticmethod
    def async_services_internal():
        return {
            "light": {
                "turn_on": SimpleNamespace(
                    schema=vol.Schema({vol.Optional("entity_id"): str})
                )
            }
        }


def test_service_rules_reject_unknown_wildcard_and_duplicates() -> None:
    """Only existing, exact, unique service pairs are accepted."""
    hass = SimpleNamespace(services=Services())
    with pytest.raises(vol.Invalid):
        validate_service_rules(
            hass,
            [{"domain": "light", "service": "*"}],
            True,
        )
    with pytest.raises(vol.Invalid):
        validate_service_rules(
            hass,
            [{"domain": "unknown", "service": "run"}],
            True,
        )
    with pytest.raises(vol.Invalid):
        validate_service_rules(
            hass,
            [
                {"domain": "light", "service": "turn_on"},
                {"domain": "light", "service": "turn_on"},
            ],
            True,
        )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ja, bitte.", "confirm"),
        ("Yes please", "confirm"),
        ("Nein, danke.", "cancel"),
        ("Don't do it", "cancel"),
        ("Wie ist das Wetter?", "unclear"),
        ("Ja, aber nicht jetzt", "unclear"),
    ],
)
def test_confirmation_classification(text: str, expected: str) -> None:
    """Only explicitly supported, unambiguous replies are actionable."""
    assert classify_confirmation(text) == expected


async def test_confirmation_tools_only_exist_on_later_turn() -> None:
    """Creating a pending action does not mutate the current API instance."""
    store = ConfirmationStore()
    hass = SimpleNamespace()
    api = CombinedAPI(
        hass,
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        store=store,
        enable_assist_tools=False,
        service_rules=[],
        confirmation_decision="confirm",
    )
    context = SimpleNamespace(context=None)
    first = await api.async_get_api_instance(context)
    assert CONFIRMATION_TOOL_NAME not in {tool.name for tool in first.tools}

    store.create(
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        context=None,
        domain="notify",
        service="send_message",
        service_data={"message": "Hello"},
    )
    assert CONFIRMATION_TOOL_NAME not in {tool.name for tool in first.tools}

    second = await api.async_get_api_instance(context)
    assert {tool.name for tool in second.tools} == {CONFIRMATION_TOOL_NAME}

    cancel_api = CombinedAPI(
        hass,
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        store=store,
        enable_assist_tools=False,
        service_rules=[],
        confirmation_decision="cancel",
    )
    cancel_instance = await cancel_api.async_get_api_instance(context)
    assert {tool.name for tool in cancel_instance.tools} == {CANCEL_TOOL_NAME}


async def test_pending_action_is_not_replaced(monkeypatch) -> None:
    """A second service request cannot overwrite a pending confirmation."""
    store = ConfirmationStore()
    hass = SimpleNamespace(services=ServiceRegistry())
    rule = ServiceRule("light", "turn_on", False, True)
    api = CombinedAPI(
        hass,
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        store=store,
        enable_assist_tools=False,
        service_rules=[rule],
        confirmation_decision="unclear",
    )
    monkeypatch.setattr(
        "custom_components.leoncode_llm_conversation.service_tools._validate_service_data",
        lambda _hass, _rule, data: data,
    )
    tool = ServiceTool(api, rule)
    llm_context = SimpleNamespace(context=None)

    first = await tool.async_call(
        hass,
        SimpleNamespace(tool_args={"entity_id": "light.first"}),
        llm_context,
    )
    second = await tool.async_call(
        hass,
        SimpleNamespace(tool_args={"entity_id": "light.second"}),
        llm_context,
    )
    pending = store.get(
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        context=None,
    )

    assert first["requires_confirmation"] is True
    assert second["requires_confirmation"] is True
    assert pending is not None
    assert pending.service_data == {"entity_id": "light.first"}


async def test_failed_confirmation_revalidation_does_not_consume_action(
    monkeypatch,
) -> None:
    """A changed allowlist, schema, or exposure must fail before token use."""
    store = ConfirmationStore()
    hass = SimpleNamespace(services=ServiceRegistry())
    rule = ServiceRule("light", "turn_on", False, True)
    api = CombinedAPI(
        hass,
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        store=store,
        enable_assist_tools=False,
        service_rules=[rule],
        confirmation_decision="confirm",
    )
    pending = store.create(
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        context=None,
        domain="light",
        service="turn_on",
        service_data={"entity_id": "light.kitchen"},
    )
    tool = ConfirmPendingActionTool(api, pending)
    llm_context = SimpleNamespace(context=None)
    execute = AsyncMock()
    monkeypatch.setattr(
        "custom_components.leoncode_llm_conversation.service_tools._async_execute_service",
        execute,
    )
    monkeypatch.setattr(
        "custom_components.leoncode_llm_conversation.service_tools._validate_service_data",
        lambda *_args: (_ for _ in ()).throw(
            HomeAssistantError("The service target is not exposed to Assist")
        ),
    )

    with pytest.raises(HomeAssistantError):
        await tool.async_call(hass, SimpleNamespace(tool_args={}), llm_context)

    assert (
        store.get_by_token(
            pending.token,
            entry_id="entry",
            profile_id="profile",
            conversation_id="conversation",
            context=None,
        )
        == pending
    )
    execute.assert_not_awaited()


async def test_removed_allowlist_rule_does_not_consume_pending_action() -> None:
    """A pending service cannot run after its exact allowlist rule is removed."""
    store = ConfirmationStore()
    hass = SimpleNamespace(services=ServiceRegistry())
    api = CombinedAPI(
        hass,
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        store=store,
        enable_assist_tools=False,
        service_rules=[],
        confirmation_decision="confirm",
    )
    pending = store.create(
        entry_id="entry",
        profile_id="profile",
        conversation_id="conversation",
        context=None,
        domain="light",
        service="turn_on",
        service_data={"entity_id": "light.kitchen"},
    )

    with pytest.raises(HomeAssistantError, match="no longer allowlisted"):
        await ConfirmPendingActionTool(api, pending).async_call(
            hass,
            SimpleNamespace(tool_args={}),
            SimpleNamespace(context=None),
        )

    assert (
        store.get_by_token(
            pending.token,
            entry_id="entry",
            profile_id="profile",
            conversation_id="conversation",
            context=None,
        )
        == pending
    )
