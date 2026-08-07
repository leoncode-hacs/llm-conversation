"""Conversation platform for LeonCode LLM Conversation."""

from __future__ import annotations

from typing import Literal, override

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_PROMPT, MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LeonCodeConfigEntry
from .api import ProviderAuthenticationError, async_handle_chat_log
from .confirmation import ConfirmationStore
from .const import (
    CONF_ALLOWED_SERVICES,
    CONF_DEVICE_LOCATIONS,
    CONF_ENABLE_ASSIST_TOOLS,
    CONF_ENABLE_SERVICE_TOOLS,
    CONF_MODEL,
    CONF_PERSONS,
    CONF_REQUIRE_SERVICE_CONFIRMATION,
    CONF_USE_MODEL_CATALOG,
    DATA_CONFIRMATION_STORE,
    DEFAULT_ENABLE_ASSIST_TOOLS,
    DEFAULT_PROMPT,
    DEFAULT_REQUIRE_SERVICE_CONFIRMATION,
    DEFAULT_USE_MODEL_CATALOG,
    DOMAIN,
    SUBENTRY_TYPE_CONVERSATION,
)
from .entity import LeonCodeBaseEntity
from .identity import async_resolve_conversation_identity, prepare_identity_prompt
from .service_tools import (
    CombinedAPI,
    classify_confirmation,
    validate_service_rules,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    _hass: HomeAssistant,
    config_entry: LeonCodeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one conversation entity for each profile subentry."""
    for subentry in config_entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_CONVERSATION:
            continue
        async_add_entities(
            [LeonCodeConversationEntity(config_entry, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class LeonCodeConversationEntity(
    conversation.ConversationEntity,
    conversation.AbstractConversationAgent,
    LeonCodeBaseEntity,
):
    """Conversation agent backed by an OpenAI-compatible endpoint."""

    _attr_supports_streaming = True

    def __init__(self, entry: LeonCodeConfigEntry, subentry: ConfigSubentry) -> None:
        super().__init__(entry, subentry)
        if subentry.data.get(CONF_ENABLE_ASSIST_TOOLS, DEFAULT_ENABLE_ASSIST_TOOLS) or (
            subentry.data.get(CONF_ENABLE_SERVICE_TOOLS, False)
        ):
            self._attr_supported_features = (
                conversation.ConversationEntityFeature.CONTROL
            )

    @property
    @override
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    @override
    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> conversation.ConversationResult:
        options = dict(self.subentry.data)
        rules = []
        if options.get(CONF_ENABLE_SERVICE_TOOLS, False):
            rules = validate_service_rules(
                self.hass,
                options.get(CONF_ALLOWED_SERVICES, []),
                options.get(
                    CONF_REQUIRE_SERVICE_CONFIRMATION,
                    DEFAULT_REQUIRE_SERVICE_CONFIRMATION,
                ),
            )

        store: ConfirmationStore = self.hass.data[DATA_CONFIRMATION_STORE]
        tool_api = CombinedAPI(
            self.hass,
            entry_id=self.entry.entry_id,
            profile_id=self.subentry.subentry_id,
            conversation_id=chat_log.conversation_id,
            store=store,
            enable_assist_tools=options.get(
                CONF_ENABLE_ASSIST_TOOLS, DEFAULT_ENABLE_ASSIST_TOOLS
            ),
            service_rules=rules,
            confirmation_decision=classify_confirmation(user_input.text),
        )
        identity = await async_resolve_conversation_identity(
            self.hass,
            user_input.context,
            {
                CONF_PERSONS: options.get(CONF_PERSONS, []),
                CONF_DEVICE_LOCATIONS: options.get(CONF_DEVICE_LOCATIONS, []),
            },
        )
        prompt = prepare_identity_prompt(
            options.get(CONF_PROMPT) or DEFAULT_PROMPT, identity
        )
        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                tool_api,
                prompt,
                user_input.extra_system_prompt,
            )
        except conversation.ConverseError as err:
            return err.as_conversation_result()

        try:
            await async_handle_chat_log(
                client=self.entry.runtime_data.client,
                chat_log=chat_log,
                agent_id=self.entity_id,
                options=options,
                model_capabilities=(
                    self.entry.runtime_data.model_catalog.get(
                        str(options.get(CONF_MODEL, ""))
                    )
                    if options.get(CONF_USE_MODEL_CATALOG, DEFAULT_USE_MODEL_CATALOG)
                    and self.entry.runtime_data.model_catalog is not None
                    else None
                ),
            )
        except ProviderAuthenticationError:
            self.entry.async_start_reauth(self.hass)
            raise
        return conversation.async_get_result_from_chat_log(user_input, chat_log)
