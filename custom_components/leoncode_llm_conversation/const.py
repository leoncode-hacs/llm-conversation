"""Constants for LeonCode LLM Conversation."""

from __future__ import annotations

from typing import Final

from homeassistant.const import CONF_NAME, CONF_PROMPT
from homeassistant.helpers import llm

DOMAIN: Final = "leoncode_llm_conversation"
PLATFORMS: Final = ["conversation"]
SUBENTRY_TYPE_CONVERSATION: Final = "conversation"

CONF_BASE_URL: Final = "base_url"
CONF_MODEL: Final = "model"
CONF_API_MODE: Final = "api_mode"
CONF_MAX_TOKENS: Final = "max_tokens"
CONF_TEMPERATURE: Final = "temperature"
CONF_TOP_P: Final = "top_p"
CONF_MAX_TOOL_ITERATIONS: Final = "max_tool_iterations"
CONF_ENABLE_ASSIST_TOOLS: Final = "enable_assist_tools"
CONF_ENABLE_SERVICE_TOOLS: Final = "enable_service_tools"
CONF_ALLOWED_SERVICES: Final = "allowed_services"
CONF_REQUIRE_SERVICE_CONFIRMATION: Final = "require_service_confirmation"
CONF_TEST_CONNECTION: Final = "test_connection"
CONF_SERVICE_DOMAIN: Final = "domain"
CONF_SERVICE_NAME: Final = "service"
CONF_ALLOW_TARGETLESS: Final = "allow_targetless"
CONF_REQUIRE_CONFIRMATION: Final = "require_confirmation"

API_MODE_RESPONSES: Final = "responses"
API_MODE_CHAT_COMPLETIONS: Final = "chat_completions"
API_MODES: Final = (API_MODE_RESPONSES, API_MODE_CHAT_COMPLETIONS)

DEFAULT_ENDPOINT_NAME: Final = "OpenAI-compatible endpoint"
DEFAULT_PROFILE_NAME: Final = "LeonCode LLM Conversation"
DEFAULT_BASE_URL: Final = "https://api.openai.com/v1"
DEFAULT_MODEL: Final = "gpt-4o-mini"
DEFAULT_API_MODE: Final = API_MODE_RESPONSES
DEFAULT_MAX_TOKENS: Final = 1000
DEFAULT_TEMPERATURE: Final = 1.0
DEFAULT_TOP_P: Final = 1.0
DEFAULT_MAX_TOOL_ITERATIONS: Final = 10
DEFAULT_ENABLE_ASSIST_TOOLS: Final = True
DEFAULT_ENABLE_SERVICE_TOOLS: Final = False
DEFAULT_REQUIRE_SERVICE_CONFIRMATION: Final = True
DEFAULT_TEST_CONNECTION: Final = False
DEFAULT_PROMPT: Final = llm.DEFAULT_INSTRUCTIONS_PROMPT

CONFIRMATION_TTL_SECONDS: Final = 120
CONFIRMATION_TOOL_NAME: Final = "confirm_pending_action"
CANCEL_TOOL_NAME: Final = "cancel_pending_action"

DATA_CONFIRMATION_STORE: Final = f"{DOMAIN}_confirmation_store"

DEFAULT_PROFILE_OPTIONS: Final = {
    CONF_NAME: DEFAULT_PROFILE_NAME,
    CONF_MODEL: DEFAULT_MODEL,
    CONF_API_MODE: DEFAULT_API_MODE,
    CONF_PROMPT: DEFAULT_PROMPT,
    CONF_MAX_TOKENS: DEFAULT_MAX_TOKENS,
    CONF_TEMPERATURE: DEFAULT_TEMPERATURE,
    CONF_TOP_P: DEFAULT_TOP_P,
    CONF_MAX_TOOL_ITERATIONS: DEFAULT_MAX_TOOL_ITERATIONS,
    CONF_ENABLE_ASSIST_TOOLS: DEFAULT_ENABLE_ASSIST_TOOLS,
    CONF_ENABLE_SERVICE_TOOLS: DEFAULT_ENABLE_SERVICE_TOOLS,
    CONF_ALLOWED_SERVICES: [],
    CONF_REQUIRE_SERVICE_CONFIRMATION: DEFAULT_REQUIRE_SERVICE_CONFIRMATION,
    CONF_TEST_CONNECTION: DEFAULT_TEST_CONNECTION,
}
