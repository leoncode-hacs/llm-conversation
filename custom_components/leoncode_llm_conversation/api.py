"""OpenAI-compatible Responses and Chat Completions adapters."""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator
from typing import Any

import openai
from homeassistant.components import conversation
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm

from .const import (
    API_MODE_CHAT_COMPLETIONS,
    API_MODE_RESPONSES,
    CONF_API_MODE,
    CONF_ENABLE_TEMPERATURE,
    CONF_ENABLE_TOP_P,
    CONF_MAX_TOKENS,
    CONF_MAX_TOOL_ITERATIONS,
    CONF_MODEL,
    CONF_REASONING_EFFORT,
    CONF_TEMPERATURE,
    CONF_TOP_P,
    DEFAULT_API_MODE,
    DEFAULT_ENABLE_TEMPERATURE,
    DEFAULT_ENABLE_TOP_P,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MAX_TOOL_ITERATIONS,
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_TEMPERATURE,
    DEFAULT_TOP_P,
)
from .model_catalog import ModelCapabilities
from .tool_calling import (
    chat_messages,
    chat_tools,
    normalize_tool_arguments,
    parse_arguments,
    response_tools,
    responses_messages,
)


class ProviderError(HomeAssistantError):
    """Provider request failed without exposing credentials."""


class ProviderAuthenticationError(ProviderError):
    """Provider rejected the configured credentials."""


_OPTIONAL_PROVIDER_PARAMETERS = {
    "reasoning": "reasoning",
    "reasoning.effort": "reasoning",
    "reasoning_effort": "reasoning_effort",
    "temperature": "temperature",
    "top_p": "top_p",
}
_UNSUPPORTED_PARAMETER_PATTERN = re.compile(
    r"unsupported parameter(?:\s*:\s*|\s+[`'\"]?)([a-zA-Z0-9_.-]+)",
    re.IGNORECASE,
)


def _integer_option(options: dict[str, Any], key: str, default: int) -> int:
    """Return a numeric profile option as an integer.

    Home Assistant's NumberSelector serializes values as floats, including
    selectors whose step is one.  Normalize at the API boundary so existing
    config entries remain compatible and values passed to ``range`` and the
    OpenAI client always have the expected type.
    """
    return int(options.get(key, default))


async def async_test_connection(
    client: openai.AsyncOpenAI, options: dict[str, Any]
) -> None:
    """Run an optional minimal, tool-free model request."""
    model = options.get(CONF_MODEL, DEFAULT_MODEL)
    if options.get(CONF_API_MODE, DEFAULT_API_MODE) == API_MODE_RESPONSES:
        response = await client.responses.create(
            model=model,
            input="Reply with OK.",
            max_output_tokens=4,
        )
        if not getattr(response, "output", None):
            raise ProviderError("Provider returned no response output")
        return

    response = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Reply with OK."}],
        max_tokens=4,
    )
    if not response.choices:
        raise ProviderError("Provider returned no completion choices")


async def async_handle_chat_log(
    *,
    client: openai.AsyncOpenAI,
    chat_log: conversation.ChatLog,
    agent_id: str,
    options: dict[str, Any],
    model_capabilities: ModelCapabilities | None = None,
) -> None:
    """Run the selected API adapter until text or the tool limit is reached."""
    mode = options.get(CONF_API_MODE, DEFAULT_API_MODE)
    if mode == API_MODE_RESPONSES:
        await _async_responses(client, chat_log, agent_id, options, model_capabilities)
    elif mode == API_MODE_CHAT_COMPLETIONS:
        await _async_chat_completions(
            client, chat_log, agent_id, options, model_capabilities
        )
    else:
        raise ProviderError(f"Unsupported API mode: {mode}")


async def _async_responses(
    client: openai.AsyncOpenAI,
    chat_log: conversation.ChatLog,
    agent_id: str,
    options: dict[str, Any],
    model_capabilities: ModelCapabilities | None = None,
) -> None:
    max_tool_iterations = _integer_option(
        options, CONF_MAX_TOOL_ITERATIONS, DEFAULT_MAX_TOOL_ITERATIONS
    )
    max_tokens = _integer_option(options, CONF_MAX_TOKENS, DEFAULT_MAX_TOKENS)
    for _ in range(max_tool_iterations):
        kwargs: dict[str, Any] = {
            "model": options.get(CONF_MODEL, DEFAULT_MODEL),
            "input": responses_messages(chat_log.content),
            "max_output_tokens": max_tokens,
            "stream": True,
        }
        _add_optional_parameters(
            kwargs,
            options,
            model_capabilities,
            responses_api=True,
        )
        if tools := response_tools(chat_log.llm_api):
            kwargs["tools"] = tools
        try:
            stream = await _async_create_with_parameter_fallback(
                client.responses.create, kwargs, responses_api=True
            )
            async for _content in chat_log.async_add_delta_content_stream(
                agent_id, _responses_stream(chat_log, stream)
            ):
                pass
        except openai.OpenAIError as err:
            raise _provider_error(err) from err
        if not chat_log.unresponded_tool_results:
            return
    raise ProviderError("Maximum number of tool iterations reached")


async def _responses_stream(
    chat_log: conversation.ChatLog, stream: Any
) -> AsyncGenerator[conversation.AssistantContentDeltaDict]:
    calls: dict[str, dict[str, str]] = {}
    emitted_role = False
    emitted_content = False
    try:
        async for event in stream:
            event_type = getattr(event, "type", "")
            if event_type == "response.output_text.delta":
                if not emitted_role:
                    emitted_role = True
                    yield {"role": "assistant"}
                if delta := getattr(event, "delta", None):
                    emitted_content = True
                    yield {"content": delta}
            elif event_type == "response.output_item.added":
                item = getattr(event, "item", None)
                if getattr(item, "type", None) == "function_call":
                    item_id = getattr(item, "id", "")
                    call_id = getattr(item, "call_id", None) or item_id
                    calls[item_id] = {
                        "id": call_id,
                        "name": getattr(item, "name", ""),
                        "arguments": getattr(item, "arguments", "") or "",
                    }
                    emitted_content = True
                    if not emitted_role:
                        emitted_role = True
                        yield {"role": "assistant"}
            elif event_type == "response.function_call_arguments.delta":
                item_id = getattr(event, "item_id", None) or getattr(
                    event, "call_id", ""
                )
                if item_id in calls:
                    calls[item_id]["arguments"] += getattr(event, "delta", "") or ""
            elif event_type == "response.function_call_arguments.done":
                item_id = getattr(event, "item_id", None) or getattr(
                    event, "call_id", ""
                )
                call = _pop_response_call(calls, item_id)
                if call is not None:
                    arguments = getattr(event, "arguments", None) or call["arguments"]
                    yield {
                        "tool_calls": [
                            _response_tool_input(
                                getattr(chat_log, "llm_api", None), call, arguments
                            )
                        ]
                    }
            elif event_type == "response.output_item.done":
                item = getattr(event, "item", None)
                item_id = getattr(item, "id", "")
                call_id = getattr(item, "call_id", "")
                call = _pop_response_call(calls, item_id or call_id)
                if call is not None:
                    arguments = getattr(item, "arguments", None) or call["arguments"]
                    yield {
                        "tool_calls": [
                            _response_tool_input(
                                getattr(chat_log, "llm_api", None), call, arguments
                            )
                        ]
                    }
            elif event_type == "response.completed":
                usage = getattr(getattr(event, "response", None), "usage", None)
                if usage:
                    chat_log.async_trace(
                        {
                            "stats": {
                                "input_tokens": getattr(usage, "input_tokens", 0),
                                "output_tokens": getattr(usage, "output_tokens", 0),
                            }
                        }
                    )
            elif event_type in {
                "response.failed",
                "response.error",
                "response.incomplete",
            }:
                raise ProviderError(
                    "Provider returned an incomplete or failed response"
                )
    except (ValueError, TypeError) as err:
        raise ProviderError("Provider returned invalid tool arguments") from err
    if calls:
        raise ProviderError("Provider returned incomplete tool calls")
    if not emitted_content:
        raise ProviderError("Provider returned no response content")


def _pop_response_call(
    calls: dict[str, dict[str, str]], event_id: str
) -> dict[str, str] | None:
    """Pop a Responses tool call by item ID or provider call ID."""
    if event_id in calls:
        return calls.pop(event_id)
    for item_id, call in calls.items():
        if call["id"] == event_id:
            return calls.pop(item_id)
    return None


def _response_tool_input(
    api: llm.APIInstance | None, call: dict[str, str], arguments: str
) -> llm.ToolInput:
    """Validate and convert one complete Responses tool call."""
    if not call["id"] or not call["name"]:
        raise ProviderError("Provider returned an incomplete tool call")
    tool_args = normalize_tool_arguments(
        api, call["name"], parse_arguments(arguments)
    )
    return llm.ToolInput(
        id=call["id"],
        tool_name=call["name"],
        tool_args=tool_args,
    )


async def _async_chat_completions(
    client: openai.AsyncOpenAI,
    chat_log: conversation.ChatLog,
    agent_id: str,
    options: dict[str, Any],
    model_capabilities: ModelCapabilities | None = None,
) -> None:
    max_tool_iterations = _integer_option(
        options, CONF_MAX_TOOL_ITERATIONS, DEFAULT_MAX_TOOL_ITERATIONS
    )
    max_tokens = _integer_option(options, CONF_MAX_TOKENS, DEFAULT_MAX_TOKENS)
    for _ in range(max_tool_iterations):
        kwargs: dict[str, Any] = {
            "model": options.get(CONF_MODEL, DEFAULT_MODEL),
            "messages": chat_messages(chat_log.content),
            "max_tokens": max_tokens,
            "stream": True,
        }
        _add_optional_parameters(
            kwargs,
            options,
            model_capabilities,
            responses_api=False,
        )
        if tools := chat_tools(chat_log.llm_api):
            kwargs.update({"tools": tools, "tool_choice": "auto"})
        try:
            stream = await _async_create_with_parameter_fallback(
                client.chat.completions.create, kwargs, responses_api=False
            )
            async for _content in chat_log.async_add_delta_content_stream(
                agent_id, _chat_stream(chat_log, stream)
            ):
                pass
        except openai.OpenAIError as err:
            raise _provider_error(err) from err
        if not chat_log.unresponded_tool_results:
            return
    raise ProviderError("Maximum number of tool iterations reached")


def _add_optional_parameters(
    kwargs: dict[str, Any],
    options: dict[str, Any],
    model_capabilities: ModelCapabilities | None,
    *,
    responses_api: bool,
) -> None:
    """Add only explicitly enabled parameters not rejected by catalog data."""
    temperature_supported = (
        model_capabilities is None
        or model_capabilities.supports_temperature is not False
    )
    if (
        options.get(CONF_ENABLE_TEMPERATURE, DEFAULT_ENABLE_TEMPERATURE)
        and temperature_supported
    ):
        kwargs["temperature"] = options.get(CONF_TEMPERATURE, DEFAULT_TEMPERATURE)
    if options.get(CONF_ENABLE_TOP_P, DEFAULT_ENABLE_TOP_P) and temperature_supported:
        kwargs["top_p"] = options.get(CONF_TOP_P, DEFAULT_TOP_P)

    effort = str(options.get(CONF_REASONING_EFFORT, DEFAULT_REASONING_EFFORT)).strip()
    reasoning_supported = (
        model_capabilities is None or model_capabilities.supports_reasoning is not False
    )
    if effort and effort != DEFAULT_REASONING_EFFORT and reasoning_supported:
        if responses_api:
            kwargs["reasoning"] = {"effort": effort}
        else:
            kwargs["reasoning_effort"] = effort


def _unsupported_optional_parameter(err: openai.BadRequestError) -> str | None:
    """Extract one explicitly unsupported safe optional parameter."""
    match = _UNSUPPORTED_PARAMETER_PATTERN.search(str(err))
    if match is None:
        return None
    return _OPTIONAL_PROVIDER_PARAMETERS.get(match.group(1).lower())


async def _async_create_with_parameter_fallback(
    create: Any,
    kwargs: dict[str, Any],
    *,
    responses_api: bool,
) -> Any:
    """Retry after a provider explicitly rejects a known optional parameter."""
    request = dict(kwargs)
    removed: set[str] = set()
    while True:
        try:
            return await create(**request)
        except openai.BadRequestError as err:
            parameter = _unsupported_optional_parameter(err)
            request_key = (
                "reasoning"
                if responses_api
                and parameter
                in {
                    "reasoning",
                    "reasoning_effort",
                }
                else parameter
            )
            if (
                request_key is None
                or request_key not in request
                or request_key in removed
            ):
                raise
            removed.add(request_key)
            request.pop(request_key)


async def _chat_stream(
    chat_log: conversation.ChatLog, stream: Any
) -> AsyncGenerator[conversation.AssistantContentDeltaDict]:
    calls: dict[int, dict[str, str]] = {}
    emitted_content = False
    yield {"role": "assistant"}
    try:
        async for chunk in stream:
            usage = getattr(chunk, "usage", None)
            if usage:
                chat_log.async_trace(
                    {
                        "stats": {
                            "input_tokens": getattr(usage, "prompt_tokens", 0),
                            "output_tokens": getattr(usage, "completion_tokens", 0),
                        }
                    }
                )
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if getattr(delta, "content", None):
                emitted_content = True
                yield {"content": str(delta.content)}
            for part in getattr(delta, "tool_calls", None) or []:
                emitted_content = True
                call = calls.setdefault(
                    part.index, {"id": "", "name": "", "arguments": ""}
                )
                if part.id:
                    call["id"] = part.id
                if part.function:
                    call["name"] += part.function.name or ""
                    call["arguments"] += part.function.arguments or ""
            if choice.finish_reason in {"tool_calls", "stop"} and calls:
                yield {
                    "tool_calls": [
                        llm.ToolInput(
                            id=call["id"],
                            tool_name=call["name"],
                            tool_args=normalize_tool_arguments(
                                getattr(chat_log, "llm_api", None),
                                call["name"],
                                parse_arguments(call["arguments"]),
                            ),
                        )
                        for _, call in sorted(calls.items())
                    ]
                }
                calls.clear()
            if choice.finish_reason == "length":
                raise ProviderError("Maximum output tokens reached")
    except (ValueError, TypeError) as err:
        raise ProviderError("Provider returned invalid tool arguments") from err

    if calls:
        yield {
            "tool_calls": [
                llm.ToolInput(
                    id=call["id"],
                    tool_name=call["name"],
                    tool_args=normalize_tool_arguments(
                        getattr(chat_log, "llm_api", None),
                        call["name"],
                        parse_arguments(call["arguments"]),
                    ),
                )
                for _, call in sorted(calls.items())
            ]
        }
    elif not emitted_content:
        raise ProviderError("Provider returned no completion choices or content")


def _provider_error(err: openai.OpenAIError) -> ProviderError:
    if isinstance(err, openai.AuthenticationError):
        return ProviderAuthenticationError("Authentication failed")
    if isinstance(err, openai.APIConnectionError):
        return ProviderError("Could not connect to the configured endpoint")
    if isinstance(err, openai.RateLimitError):
        return ProviderError("Provider rate limit reached")
    if isinstance(err, openai.NotFoundError):
        return ProviderError("Model or endpoint not found")
    return ProviderError("The configured provider returned an error")
