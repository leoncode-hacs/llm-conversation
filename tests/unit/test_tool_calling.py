"""Tests for provider-neutral tool conversion."""

from homeassistant.components import conversation
from homeassistant.helpers import llm

from custom_components.leoncode_llm_conversation.tool_calling import (
    chat_messages,
    normalize_tool_arguments,
    parse_arguments,
    responses_messages,
)


def test_parse_arguments_requires_object() -> None:
    """Only JSON objects are valid function arguments."""
    assert parse_arguments('{"entity_id":"light.kitchen"}') == {
        "entity_id": "light.kitchen"
    }


def test_normalize_native_intent_tool_arguments() -> None:
    """Empty optional intent slots are omitted before Home Assistant sees them."""
    intent_tool = object.__new__(llm.IntentTool)
    intent_tool.name = "HassTurnOff"
    api = type("API", (), {"tools": [intent_tool]})()

    assert normalize_tool_arguments(
        api,
        "HassTurnOff",
        {
            "name": "Nachttischlampe",
            "area": "Jan's Zimmer",
            "floor": " ",
            "domain": ["light"],
            "device_class": [],
            "optional": None,
        },
    ) == {
        "name": "Nachttischlampe",
        "area": "Jan's Zimmer",
        "domain": ["light"],
    }


def test_do_not_normalize_non_intent_tool_arguments() -> None:
    """Custom tools keep empty values because they may be meaningful."""
    custom_tool = type("Tool", (), {"name": "custom_tool"})()
    api = type("API", (), {"tools": [custom_tool]})()
    arguments = {"value": "", "items": [], "options": {}, "nullable": None}

    assert normalize_tool_arguments(api, "custom_tool", arguments) is arguments


def test_convert_tool_history() -> None:
    """Assistant calls and results are preserved for both APIs."""
    content = [
        conversation.AssistantContent(
            agent_id="agent",
            tool_calls=[
                llm.ToolInput(
                    id="call-1",
                    tool_name="HassTurnOn",
                    tool_args={"name": "Kitchen"},
                )
            ],
        ),
        conversation.ToolResultContent(
            agent_id="agent",
            tool_call_id="call-1",
            tool_name="HassTurnOn",
            tool_result={"success": True},
        ),
    ]
    assert chat_messages(content)[0]["tool_calls"][0]["id"] == "call-1"
    assert responses_messages(content)[0]["type"] == "function_call"
    assert responses_messages(content)[1]["type"] == "function_call_output"
