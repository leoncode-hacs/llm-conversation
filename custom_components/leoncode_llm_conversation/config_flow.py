"""Config flow for LeonCode LLM Conversation."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override
from urllib.parse import urlsplit, urlunsplit

import openai
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_API_KEY, CONF_NAME, CONF_PROMPT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.selector import (
    AreaSelector,
    NumberSelector,
    NumberSelectorConfig,
    ObjectSelector,
    ObjectSelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TemplateSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import ProviderError, async_test_connection
from .const import (
    API_MODES,
    CONF_ALLOW_TARGETLESS,
    CONF_ALLOWED_SERVICES,
    CONF_API_MODE,
    CONF_AREA_ID,
    CONF_BASE_URL,
    CONF_DEVICE_LOCATIONS,
    CONF_ENABLE_ASSIST_TOOLS,
    CONF_ENABLE_SERVICE_TOOLS,
    CONF_ENABLE_TEMPERATURE,
    CONF_ENABLE_TOP_P,
    CONF_MAX_TOKENS,
    CONF_MAX_TOOL_ITERATIONS,
    CONF_MODEL,
    CONF_PERSON_NAME,
    CONF_PERSONS,
    CONF_REASONING_EFFORT,
    CONF_REQUIRE_CONFIRMATION,
    CONF_REQUIRE_SERVICE_CONFIRMATION,
    CONF_SERVICE_DOMAIN,
    CONF_SERVICE_NAME,
    CONF_TEMPERATURE,
    CONF_TEST_CONNECTION,
    CONF_TOP_P,
    CONF_USE_MODEL_CATALOG,
    CONF_USER_ID,
    DEFAULT_BASE_URL,
    DEFAULT_ENDPOINT_NAME,
    DEFAULT_PROFILE_NAME,
    DEFAULT_PROFILE_OPTIONS,
    DOMAIN,
    SUBENTRY_TYPE_CONVERSATION,
)
from .model_catalog import ModelCatalog
from .service_tools import validate_service_rules


def normalize_base_url(value: str) -> str:
    """Validate and normalize a provider Base URL without adding a path."""
    value = value.strip()
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise vol.Invalid("Base URL must use HTTP or HTTPS and contain a host")
    if parsed.username or parsed.password or parsed.fragment or parsed.query:
        raise vol.Invalid("Base URL must not contain credentials, query, or fragment")
    path = parsed.path.rstrip("/")
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))


def _normalize_integer_profile_options(data: dict[str, Any]) -> None:
    """Persist integer-only NumberSelector options canonically."""
    data[CONF_MAX_TOKENS] = int(data[CONF_MAX_TOKENS])
    data[CONF_MAX_TOOL_ITERATIONS] = int(data[CONF_MAX_TOOL_ITERATIONS])


async def _async_normalize_persons(
    hass: HomeAssistant, data: dict[str, Any]
) -> None:
    """Validate and normalize explicitly configured people."""
    users = {user.id for user in await hass.auth.async_get_users()}
    areas = ar.async_get(hass)
    persons: list[dict[str, str]] = []
    seen_users: set[str] = set()
    for raw_person in data.get(CONF_PERSONS, []):
        if not isinstance(raw_person, dict):
            raise vol.Invalid("Invalid person")
        raw_user_id = raw_person.get(CONF_USER_ID)
        raw_person_name = raw_person.get(CONF_PERSON_NAME)
        raw_area_id = raw_person.get(CONF_AREA_ID)
        user_id = "" if raw_user_id is None else str(raw_user_id).strip()
        person_name = (
            "" if raw_person_name is None else str(raw_person_name).strip()
        )
        area_id = "" if raw_area_id is None else str(raw_area_id).strip()
        if (
            not user_id
            or not person_name
            or user_id not in users
            or (area_id and areas.async_get_area(area_id) is None)
            or user_id in seen_users
        ):
            raise vol.Invalid("Invalid person")
        seen_users.add(user_id)
        person = {CONF_USER_ID: user_id, CONF_PERSON_NAME: person_name}
        if area_id:
            person[CONF_AREA_ID] = area_id
        persons.append(person)
    data[CONF_PERSONS] = persons


async def _async_normalize_device_locations(
    hass: HomeAssistant, data: dict[str, Any]
) -> None:
    """Validate anonymous device accounts with a fixed area context."""
    users = {user.id for user in await hass.auth.async_get_users()}
    areas = ar.async_get(hass)
    locations: list[dict[str, str]] = []
    seen_users: set[str] = set()
    person_users = {
        str(person.get(CONF_USER_ID, "")).strip()
        for person in data.get(CONF_PERSONS, [])
        if isinstance(person, dict)
    }
    for raw_location in data.get(CONF_DEVICE_LOCATIONS, []):
        if not isinstance(raw_location, dict):
            raise vol.Invalid("Invalid device location")
        raw_user_id = raw_location.get(CONF_USER_ID)
        raw_area_id = raw_location.get(CONF_AREA_ID)
        user_id = "" if raw_user_id is None else str(raw_user_id).strip()
        area_id = "" if raw_area_id is None else str(raw_area_id).strip()
        if (
            not user_id
            or not area_id
            or user_id not in users
            or areas.async_get_area(area_id) is None
            or user_id in seen_users
            or user_id in person_users
        ):
            raise vol.Invalid("Invalid device location")
        seen_users.add(user_id)
        locations.append({CONF_USER_ID: user_id, CONF_AREA_ID: area_id})
    data[CONF_DEVICE_LOCATIONS] = locations


def _endpoint_schema(suggested: Mapping[str, Any] | None = None) -> vol.Schema:
    values = suggested or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_NAME, default=values.get(CONF_NAME, DEFAULT_ENDPOINT_NAME)
            ): TextSelector(),
            vol.Required(CONF_API_KEY): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Required(
                CONF_BASE_URL, default=values.get(CONF_BASE_URL, DEFAULT_BASE_URL)
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
        }
    )


class LeonCodeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure an OpenAI-compatible endpoint."""

    VERSION = 1
    MINOR_VERSION = 0

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                user_input[CONF_BASE_URL] = normalize_base_url(
                    user_input[CONF_BASE_URL]
                )
            except vol.Invalid:
                errors[CONF_BASE_URL] = "invalid_base_url"
            else:
                self._async_abort_entries_match(
                    {CONF_BASE_URL: user_input[CONF_BASE_URL]}
                )
                title = str(user_input[CONF_NAME]).strip() or DEFAULT_ENDPOINT_NAME
                user_input[CONF_NAME] = title
                return self.async_create_entry(
                    title=title,
                    data=user_input,
                    subentries=[
                        {
                            "subentry_type": SUBENTRY_TYPE_CONVERSATION,
                            "data": DEFAULT_PROFILE_OPTIONS,
                            "title": DEFAULT_PROFILE_NAME,
                            "unique_id": None,
                        }
                    ],
                )
        return self.async_show_form(
            step_id="user",
            data_schema=_endpoint_schema(user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_update_and_abort(
                self._get_reauth_entry(),
                data_updates={CONF_API_KEY: user_input[CONF_API_KEY]},
            )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
        )

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_TYPE_CONVERSATION: ConversationProfileFlow}


class ConversationProfileFlow(ConfigSubentryFlow):
    """Create and edit conversation profiles."""

    options: dict[str, Any]

    def _model_catalog(self) -> ModelCatalog | None:
        """Return the best-effort catalog loaded for the endpoint."""
        return self._get_entry().runtime_data.model_catalog

    def _model_options(self) -> list[dict[str, str]]:
        """Build model selector options from the provider catalog."""
        catalog = self._model_catalog()
        if catalog is None:
            return []
        return [
            {"value": model.model_id, "label": model.display_name}
            for model in sorted(
                catalog.models.values(), key=lambda item: item.display_name.casefold()
            )
        ]

    def _reasoning_efforts(self, model_id: str) -> list[str]:
        """Return catalog-specific or portable reasoning effort choices."""
        catalog = self._model_catalog()
        model = catalog.get(model_id) if catalog else None
        if model and model.reasoning_efforts:
            return ["auto", *model.reasoning_efforts]
        return [
            "auto",
            "none",
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
            "ultra",
        ]

    @property
    def _is_new(self) -> bool:
        return self.source == "user"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        self.options = DEFAULT_PROFILE_OPTIONS.copy()
        return await self.async_step_init(user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        self.options = dict(self._get_reconfigure_subentry().data)
        return await self.async_step_init(user_input)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            title = str(data[CONF_NAME]).strip() or DEFAULT_PROFILE_NAME
            data[CONF_NAME] = title
            _normalize_integer_profile_options(data)
            try:
                await _async_normalize_persons(self.hass, data)
            except vol.Invalid:
                errors[CONF_PERSONS] = "invalid_person"
            try:
                await _async_normalize_device_locations(self.hass, data)
            except vol.Invalid:
                errors[CONF_DEVICE_LOCATIONS] = "invalid_device_location"
            try:
                rules = validate_service_rules(
                    self.hass,
                    data.get(CONF_ALLOWED_SERVICES, []),
                    data.get(CONF_REQUIRE_SERVICE_CONFIRMATION, True),
                )
                data[CONF_ALLOWED_SERVICES] = [
                    {
                        CONF_SERVICE_DOMAIN: rule.domain,
                        CONF_SERVICE_NAME: rule.service,
                        CONF_ALLOW_TARGETLESS: rule.allow_targetless,
                        CONF_REQUIRE_CONFIRMATION: rule.require_confirmation,
                    }
                    for rule in rules
                ]
            except vol.Invalid:
                errors[CONF_ALLOWED_SERVICES] = "invalid_service"

            if not errors and data.get(CONF_TEST_CONNECTION):
                try:
                    await async_test_connection(entry.runtime_data.client, data)
                except openai.AuthenticationError:
                    errors["base"] = "invalid_auth"
                except openai.APIConnectionError:
                    errors["base"] = "cannot_connect"
                except openai.RateLimitError:
                    errors["base"] = "rate_limited"
                except openai.NotFoundError:
                    errors["base"] = "model_or_endpoint_not_found"
                except openai.BadRequestError, ProviderError:
                    errors["base"] = "invalid_provider_response"
                except openai.OpenAIError:
                    errors["base"] = "unknown_provider_error"

            if not errors:
                data[CONF_TEST_CONNECTION] = False
                if self._is_new:
                    return self.async_create_entry(title=title, data=data)
                return self.async_update_and_abort(
                    entry,
                    self._get_reconfigure_subentry(),
                    title=title,
                    data=data,
                )

        current_title = (
            DEFAULT_PROFILE_NAME
            if self._is_new
            else self._get_reconfigure_subentry().title
        )
        schema: dict[Any, Any] = {
            vol.Required(CONF_NAME, default=current_title): TextSelector()
        }
        model_id = str(
            (user_input or {}).get(
                CONF_MODEL,
                self.options.get(CONF_MODEL, DEFAULT_PROFILE_OPTIONS[CONF_MODEL]),
            )
        )
        model_options = self._model_options()
        users = [
            {"value": user.id, "label": user.name or user.id}
            for user in sorted(
                await self.hass.auth.async_get_users(),
                key=lambda item: (item.name or item.id).casefold(),
            )
            if user.is_active and not user.system_generated
        ]
        model_selector = (
            SelectSelector(
                SelectSelectorConfig(
                    options=model_options,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
            if model_options
            else TextSelector()
        )
        schema.update(
            {
                vol.Required(CONF_MODEL): model_selector,
                vol.Required(CONF_API_MODE): SelectSelector(
                    SelectSelectorConfig(
                        options=list(API_MODES),
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_API_MODE,
                    )
                ),
                vol.Optional(CONF_PROMPT): TemplateSelector(),
                vol.Required(CONF_MAX_TOKENS): NumberSelector(
                    NumberSelectorConfig(min=1, max=128000, step=1)
                ),
                vol.Required(CONF_USE_MODEL_CATALOG): bool,
                vol.Required(CONF_REASONING_EFFORT): SelectSelector(
                    SelectSelectorConfig(
                        options=self._reasoning_efforts(model_id),
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_REASONING_EFFORT,
                    )
                ),
                vol.Required(CONF_ENABLE_TEMPERATURE): bool,
                vol.Required(CONF_TEMPERATURE): NumberSelector(
                    NumberSelectorConfig(min=0, max=2, step=0.05)
                ),
                vol.Required(CONF_ENABLE_TOP_P): bool,
                vol.Required(CONF_TOP_P): NumberSelector(
                    NumberSelectorConfig(min=0, max=1, step=0.05)
                ),
                vol.Required(CONF_MAX_TOOL_ITERATIONS): NumberSelector(
                    NumberSelectorConfig(min=1, max=50, step=1)
                ),
                vol.Required(CONF_ENABLE_ASSIST_TOOLS): bool,
                vol.Optional(CONF_PERSONS): ObjectSelector(
                    ObjectSelectorConfig(
                        multiple=True,
                        label_field=CONF_PERSON_NAME,
                        translation_key=CONF_PERSONS,
                        fields={
                            CONF_USER_ID: {
                                "required": True,
                                "selector": SelectSelector(
                                    SelectSelectorConfig(
                                        options=users,
                                        mode=SelectSelectorMode.DROPDOWN,
                                    )
                                ),
                            },
                            CONF_PERSON_NAME: {
                                "required": True,
                                "selector": TextSelector(),
                            },
                            CONF_AREA_ID: {
                                "selector": AreaSelector(),
                            },
                        },
                    )
                ),
                vol.Optional(CONF_DEVICE_LOCATIONS): ObjectSelector(
                    ObjectSelectorConfig(
                        multiple=True,
                        label_field=CONF_USER_ID,
                        translation_key=CONF_DEVICE_LOCATIONS,
                        fields={
                            CONF_USER_ID: {
                                "required": True,
                                "selector": SelectSelector(
                                    SelectSelectorConfig(
                                        options=users,
                                        mode=SelectSelectorMode.DROPDOWN,
                                    )
                                ),
                            },
                            CONF_AREA_ID: {
                                "required": True,
                                "selector": AreaSelector(),
                            },
                        },
                    )
                ),
                vol.Required(CONF_ENABLE_SERVICE_TOOLS): bool,
                vol.Optional(CONF_ALLOWED_SERVICES): ObjectSelector(
                    ObjectSelectorConfig(
                        multiple=True,
                        label_field=CONF_SERVICE_NAME,
                        translation_key=CONF_ALLOWED_SERVICES,
                        fields={
                            CONF_SERVICE_DOMAIN: {
                                "required": True,
                                "selector": TextSelector(),
                            },
                            CONF_SERVICE_NAME: {
                                "required": True,
                                "selector": TextSelector(),
                            },
                            CONF_ALLOW_TARGETLESS: {
                                "selector": {"boolean": {}},
                            },
                            CONF_REQUIRE_CONFIRMATION: {
                                "selector": {"boolean": {}},
                            },
                        },
                    )
                ),
                vol.Required(CONF_REQUIRE_SERVICE_CONFIRMATION): bool,
                vol.Required(CONF_TEST_CONNECTION): bool,
            }
        )
        suggested = (
            DEFAULT_PROFILE_OPTIONS
            | self.options
            | {CONF_NAME: current_title}
            | (user_input or {})
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), suggested
            ),
            errors=errors,
        )
