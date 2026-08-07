"""Allowlisted Home Assistant service tools and confirmation support."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, override

import voluptuous as vol
from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)
from homeassistant.util.json import JsonObjectType

from .confirmation import ConfirmationStore, PendingAction
from .const import (
    CANCEL_TOOL_NAME,
    CONF_ALLOW_TARGETLESS,
    CONF_REQUIRE_CONFIRMATION,
    CONF_SERVICE_DOMAIN,
    CONF_SERVICE_NAME,
    CONFIRMATION_TOOL_NAME,
    DOMAIN,
)

_SAFE_NAME = re.compile(r"^[a-z0-9_]+$")
_NORMALIZE_CONFIRMATION = re.compile(r"[^\wäöüß]+", re.IGNORECASE)

type ConfirmationDecision = Literal["confirm", "cancel", "unclear"]

_CONFIRM_PHRASES = {
    "bestätigen",
    "bestätigt",
    "do it",
    "go ahead",
    "ja",
    "ja bitte",
    "ja bitte ausführen",
    "ja bitte mach das",
    "ja mach das",
    "yes",
    "yes please",
}
_CANCEL_PHRASES = {
    "abbrechen",
    "cancel",
    "do not do it",
    "don t do it",
    "lass es",
    "nein",
    "nein bitte nicht",
    "nein danke",
    "nicht ausführen",
    "nicht machen",
    "no",
    "no thanks",
}

SERVICE_PROMPT = """General Home Assistant service tools are strictly allowlisted.
Use only the offered service tools and only with targets the user requested.
Never claim that a service ran when a tool result reports an error.
If a tool result says confirmation is required, ask the user a short, explicit
confirmation question and do not claim that the action has run."""

CONFIRMATION_PROMPT = """A validated Home Assistant action is awaiting confirmation.
Call confirm_pending_action only if this latest user message clearly confirms that
pending action. Call cancel_pending_action only if the user clearly rejects it.
For an unclear or unrelated message, call neither tool; the action must remain pending.
Never infer confirmation from an earlier assistant message."""


@dataclass(frozen=True, slots=True)
class ServiceRule:
    """Validated allowlist rule."""

    domain: str
    service: str
    allow_targetless: bool
    require_confirmation: bool

    @property
    def tool_name(self) -> str:
        """Return a stable tool name."""
        return f"ha_service_{self.domain}_{self.service}"


def validate_service_rules(
    hass: HomeAssistant,
    raw_rules: list[dict[str, Any]],
    default_confirmation: bool,
) -> list[ServiceRule]:
    """Validate and normalize configured service rules."""
    rules: list[ServiceRule] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_rules:
        domain = str(raw.get(CONF_SERVICE_DOMAIN, "")).strip().lower()
        service = str(raw.get(CONF_SERVICE_NAME, "")).strip().lower()
        if (
            not domain
            or not service
            or not _SAFE_NAME.fullmatch(domain)
            or not _SAFE_NAME.fullmatch(service)
            or "*" in domain
            or "*" in service
        ):
            raise vol.Invalid("Invalid service domain or service name")
        if not hass.services.has_service(domain, service):
            raise vol.Invalid(f"Unknown Home Assistant service: {domain}.{service}")
        if (domain, service) in seen:
            raise vol.Invalid(f"Duplicate Home Assistant service: {domain}.{service}")
        seen.add((domain, service))
        rules.append(
            ServiceRule(
                domain=domain,
                service=service,
                allow_targetless=bool(raw.get(CONF_ALLOW_TARGETLESS, False)),
                require_confirmation=bool(
                    raw.get(CONF_REQUIRE_CONFIRMATION, default_confirmation)
                ),
            )
        )
    return rules


def classify_confirmation(text: str) -> ConfirmationDecision:
    """Classify only a deliberately small set of unambiguous replies."""
    normalized = _NORMALIZE_CONFIRMATION.sub(" ", text.casefold()).strip()
    if normalized in _CANCEL_PHRASES:
        return "cancel"
    if normalized in _CONFIRM_PHRASES:
        return "confirm"
    return "unclear"


class CombinedAPI(llm.API):
    """Per-turn API combining Assist, allowlisted services, or confirmations."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        store: ConfirmationStore,
        enable_assist_tools: bool,
        service_rules: list[ServiceRule],
        confirmation_decision: ConfirmationDecision,
    ) -> None:
        super().__init__(
            hass=hass,
            id=f"{DOMAIN}_{profile_id}",
            name="LeonCode LLM Conversation",
        )
        self._entry_id = entry_id
        self._profile_id = profile_id
        self._conversation_id = conversation_id
        self._store = store
        self._enable_assist_tools = enable_assist_tools
        self._service_rules = service_rules
        self._confirmation_decision = confirmation_decision

    @override
    async def async_get_api_instance(
        self, llm_context: llm.LLMContext
    ) -> llm.APIInstance:
        """Build a fixed tool set for this user turn."""
        pending = self._store.get(
            entry_id=self._entry_id,
            profile_id=self._profile_id,
            conversation_id=self._conversation_id,
            context=llm_context.context,
        )
        prompt_parts: list[str] = []
        tools: list[llm.Tool] = []
        serializer = llm.selector_serializer
        if self._enable_assist_tools:
            assist = await llm.async_get_api(
                self.hass, llm.LLM_API_ASSIST, llm_context
            )
            prompt_parts.append(assist.api_prompt)
            tools.extend(assist.tools)
            serializer = assist.custom_serializer or serializer

        # A pending action must not be replaced by a new service tool call. Native
        # Assist tools stay available for unrelated Home Assistant requests.
        if self._service_rules and pending is None:
            prompt_parts.append(SERVICE_PROMPT)
            tools.extend(ServiceTool(self, rule) for rule in self._service_rules)

        if pending is not None:
            prompt_parts.append(CONFIRMATION_PROMPT)
            if self._confirmation_decision == "confirm":
                tools.append(ConfirmPendingActionTool(self, pending))
            elif self._confirmation_decision == "cancel":
                tools.append(CancelPendingActionTool(self, pending))

        names = [tool.name for tool in tools]
        if len(names) != len(set(names)):
            raise HomeAssistantError("Configured LLM tools have duplicate names")

        return llm.APIInstance(
            api=self,
            api_prompt="\n\n".join(part for part in prompt_parts if part),
            llm_context=llm_context,
            tools=tools,
            custom_serializer=serializer,
        )


class ServiceTool(llm.Tool):
    """One explicitly allowlisted Home Assistant service."""

    def __init__(self, api: CombinedAPI, rule: ServiceRule) -> None:
        self._api = api
        self._rule = rule
        self.name = rule.tool_name
        self.description = (
            f"Call the allowlisted Home Assistant service {rule.domain}.{rule.service}."
        )
        handler = api.hass.services.async_services_internal()[rule.domain][rule.service]
        self.parameters = handler.schema or vol.Schema({}, extra=vol.ALLOW_EXTRA)

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> JsonObjectType:
        """Validate, optionally defer, and execute the service."""
        service_data = _validate_service_data(hass, self._rule, tool_input.tool_args)
        if self._rule.require_confirmation:
            if self._api._store.get(
                entry_id=self._api._entry_id,
                profile_id=self._api._profile_id,
                conversation_id=self._api._conversation_id,
                context=llm_context.context,
            ):
                return {
                    "success": False,
                    "requires_confirmation": True,
                    "message": (
                        "Another action is already awaiting confirmation and was not "
                        "replaced."
                    ),
                }
            self._api._store.create(
                entry_id=self._api._entry_id,
                profile_id=self._api._profile_id,
                conversation_id=self._api._conversation_id,
                context=llm_context.context,
                domain=self._rule.domain,
                service=self._rule.service,
                service_data=service_data,
            )
            return {
                "success": False,
                "requires_confirmation": True,
                "service": f"{self._rule.domain}.{self._rule.service}",
                "message": "The action is validated but has not been executed.",
            }
        return await _async_execute_service(
            hass,
            self._rule.domain,
            self._rule.service,
            service_data,
            llm_context,
        )


class ConfirmPendingActionTool(llm.Tool):
    """Execute the action already bound to this user turn."""

    name = CONFIRMATION_TOOL_NAME
    description = "Execute the pending action after a clear user confirmation."
    parameters = vol.Schema({})

    def __init__(self, api: CombinedAPI, pending: PendingAction) -> None:
        self._api = api
        self._pending = pending

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> JsonObjectType:
        action = self._api._store.get_by_token(
            self._pending.token,
            entry_id=self._api._entry_id,
            profile_id=self._api._profile_id,
            conversation_id=self._api._conversation_id,
            context=llm_context.context,
        )
        if action is None:
            raise HomeAssistantError("The pending action is expired or no longer valid")
        rule = next(
            (
                rule
                for rule in self._api._service_rules
                if (rule.domain, rule.service) == (action.domain, action.service)
            ),
            None,
        )
        if rule is None:
            raise HomeAssistantError("The pending service is no longer allowlisted")
        service_data = _validate_service_data(hass, rule, action.service_data)

        # Revalidate the current allowlist, service schema, and Assist exposure before
        # consuming the one-time token. A failed safety check must never execute the
        # service, but it should leave the pending action available until it expires.
        consumed = self._api._store.consume(
            action.token,
            entry_id=self._api._entry_id,
            profile_id=self._api._profile_id,
            conversation_id=self._api._conversation_id,
            context=llm_context.context,
        )
        if consumed is None:
            raise HomeAssistantError("The pending action is expired or no longer valid")
        return await _async_execute_service(
            hass,
            consumed.domain,
            consumed.service,
            service_data,
            llm_context,
        )


class CancelPendingActionTool(llm.Tool):
    """Cancel the action already bound to this user turn."""

    name = CANCEL_TOOL_NAME
    description = "Discard the pending action after a clear user rejection."
    parameters = vol.Schema({})

    def __init__(self, api: CombinedAPI, pending: PendingAction) -> None:
        self._api = api
        self._pending = pending

    @override
    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> JsonObjectType:
        if not self._api._store.cancel(
            entry_id=self._api._entry_id,
            profile_id=self._api._profile_id,
            conversation_id=self._api._conversation_id,
            context=llm_context.context,
        ):
            raise HomeAssistantError("The pending action is expired or no longer valid")
        return {"success": True, "cancelled": True}


def _validate_service_data(
    hass: HomeAssistant, rule: ServiceRule, raw_data: dict[str, Any]
) -> dict[str, Any]:
    """Validate service data and enforce Assist exposure for every target."""
    if not hass.services.has_service(rule.domain, rule.service):
        raise HomeAssistantError("The allowlisted service is no longer available")
    handler = hass.services.async_services_internal()[rule.domain][rule.service]
    service_data = dict(raw_data)
    if handler.schema:
        service_data = handler.schema(service_data)

    target = TargetSelection(service_data)
    if not target.has_any_target:
        if not rule.allow_targetless:
            raise HomeAssistantError("This service requires an explicit exposed target")
        return service_data

    selected = async_extract_referenced_entity_ids(hass, target, expand_group=True)
    if (
        selected.missing_devices
        or selected.missing_areas
        or selected.missing_floors
        or selected.missing_labels
    ):
        raise HomeAssistantError("The service target contains unknown items")

    entity_ids = selected.referenced | selected.indirectly_referenced
    registry = er.async_get(hass)
    missing_entities = {
        entity_id
        for entity_id in selected.referenced
        if hass.states.get(entity_id) is None and registry.async_get(entity_id) is None
    }
    if missing_entities:
        raise HomeAssistantError("The service target contains unknown entities")
    if not entity_ids:
        raise HomeAssistantError("The service target does not resolve to an entity")
    if any(
        not async_should_expose(hass, conversation.DOMAIN, entity_id)
        for entity_id in entity_ids
    ):
        raise HomeAssistantError("The service target is not exposed to Assist")
    return service_data


async def _async_execute_service(
    hass: HomeAssistant,
    domain: str,
    service: str,
    service_data: dict[str, Any],
    llm_context: llm.LLMContext,
) -> JsonObjectType:
    """Execute a previously validated service and normalize its result."""
    support = hass.services.supports_response(domain, service)
    return_response = support is not SupportsResponse.NONE
    response = await hass.services.async_call(
        domain,
        service,
        service_data,
        blocking=True,
        context=llm_context.context,
        return_response=return_response,
    )
    result: JsonObjectType = {"success": True}
    if response is not None:
        result["response"] = response
    return result
