"""Tests for provider-neutral tool conversion."""

from homeassistant.components import conversation
from homeassistant.helpers import llm

from custom_components.leoncode_llm_conversation.tool_calling import (
    chat_messages,
    parse_arguments,
    responses_messages,
)


def test_parse_arguments_requires_object() -> None:
    """Only JSON objects are valid function arguments."""
    assert parse_arguments('{"entity_id":"light.kitchen"}') == {
        "entity_id": "light.kitchen"
    }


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
