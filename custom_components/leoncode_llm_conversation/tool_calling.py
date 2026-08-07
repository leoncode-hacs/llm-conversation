"""Shared conversion helpers for OpenAI-compatible tool calling."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.helpers import llm
from homeassistant.helpers.json import json_dumps
from voluptuous_openapi import convert


def tool_schema(
    tool: llm.Tool, custom_serializer: Callable[[Any], Any] | None
) -> dict[str, Any]:
    """Convert a Home Assistant LLM tool to portable JSON Schema."""
    schema = convert(tool.parameters, custom_serializer=custom_serializer)
    return {
        "name": tool.name,
        "description": tool.description or "",
        "parameters": schema,
    }


def response_tools(api: llm.APIInstance | None) -> list[dict[str, Any]]:
    """Return Responses API tool definitions."""
    if api is None:
        return []
    return [
        {"type": "function", **tool_schema(tool, api.custom_serializer)}
        for tool in api.tools
    ]


def chat_tools(api: llm.APIInstance | None) -> list[dict[str, Any]]:
    """Return Chat Completions tool definitions."""
    if api is None:
        return []
    return [
        {
            "type": "function",
            "function": tool_schema(tool, api.custom_serializer),
        }
        for tool in api.tools
    ]


def responses_messages(
    content_items: Iterable[conversation.Content],
) -> list[dict[str, Any]]:
    """Convert a Home Assistant chat log to Responses API input."""
    messages: list[dict[str, Any]] = []
    for item in content_items:
        if isinstance(item, conversation.ToolResultContent):
            messages.append(
                {
                    "type": "function_call_output",
                    "call_id": item.tool_call_id,
                    "output": json_dumps(item.tool_result),
                }
            )
            continue

        if item.content:
            role: Literal["user", "assistant", "developer"]
            role = "developer" if item.role == "system" else item.role
            messages.append({"type": "message", "role": role, "content": item.content})

        if isinstance(item, conversation.AssistantContent) and item.tool_calls:
            messages.extend(
                {
                    "type": "function_call",
                    "call_id": tool.id,
                    "name": tool.tool_name,
                    "arguments": json_dumps(tool.tool_args),
                }
                for tool in item.tool_calls
            )
    return messages


def chat_messages(
    content_items: Iterable[conversation.Content],
) -> list[dict[str, Any]]:
    """Convert a Home Assistant chat log to Chat Completions messages."""
    messages: list[dict[str, Any]] = []
    for item in content_items:
        if isinstance(item, conversation.ToolResultContent):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": item.tool_call_id,
                    "content": json_dumps(item.tool_result),
                }
            )
            continue

        message: dict[str, Any] = {"role": item.role, "content": item.content or ""}
        if isinstance(item, conversation.AssistantContent) and item.tool_calls:
            message["tool_calls"] = [
                {
                    "id": tool.id,
                    "type": "function",
                    "function": {
                        "name": tool.tool_name,
                        "arguments": json_dumps(tool.tool_args),
                    },
                }
                for tool in item.tool_calls
            ]
        if message["content"] or message.get("tool_calls"):
            messages.append(message)
    return messages


def parse_arguments(arguments: str) -> dict[str, Any]:
    """Parse and validate tool arguments."""
    value = json.loads(arguments or "{}")
    if not isinstance(value, dict):
        raise ValueError("Tool arguments must be a JSON object")
    return value


def normalize_tool_arguments(
    api: llm.APIInstance | None,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Remove empty optional slots from native Home Assistant intent tools.

    Compatible providers sometimes serialize unused optional function arguments as
    empty strings or arrays. Home Assistant's intent tools treat every present
    argument as a slot and correctly reject empty values such as ``floor: ""``.
    Omitting those unused slots preserves the provider's meaningful constraints and
    matches the intent tool schema semantics.

    This normalization is deliberately restricted to Home Assistant ``IntentTool``
    instances. Empty values can be meaningful for custom tools and allowlisted
    service calls, so their arguments must remain untouched.
    """
    if api is None:
        return arguments

    tool = next((tool for tool in api.tools if tool.name == tool_name), None)
    if not isinstance(tool, llm.IntentTool):
        return arguments

    return {
        key: value
        for key, value in arguments.items()
        if value is not None
        and not (isinstance(value, str) and not value.strip())
        and not (isinstance(value, (list, dict)) and not value)
    }
