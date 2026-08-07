"""Tests for both streaming API adapters."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.leoncode_llm_conversation.api import (
    ProviderError,
    _async_chat_completions,
    _async_responses,
    _chat_stream,
    _integer_option,
    _responses_stream,
)
from custom_components.leoncode_llm_conversation.const import (
    CONF_MAX_TOKENS,
    CONF_MAX_TOOL_ITERATIONS,
)


class AsyncItems:
    """Small async iterable fixture."""

    def __init__(self, *items: object) -> None:
        self._items = items

    async def __aiter__(self):
        for item in self._items:
            yield item


class TraceLog:
    """Capture usage traces required by stream adapters."""

    def __init__(self) -> None:
        self.traces: list[dict] = []

    def async_trace(self, data: dict) -> None:
        self.traces.append(data)


class AdapterChatLog(TraceLog):
    """Minimal chat log used to exercise complete API adapter requests."""

    def __init__(self) -> None:
        super().__init__()
        self.content = []
        self.llm_api = None
        self.unresponded_tool_results = []

    async def async_add_delta_content_stream(self, _agent_id: str, stream: Any):
        async for delta in stream:
            yield delta


def test_integer_option_normalizes_number_selector_floats() -> None:
    """Integer profile options tolerate Home Assistant's float serialization."""
    options = {CONF_MAX_TOOL_ITERATIONS: 10.0, CONF_MAX_TOKENS: 1000.0}

    assert _integer_option(options, CONF_MAX_TOOL_ITERATIONS, 10) == 10
    assert _integer_option(options, CONF_MAX_TOKENS, 1000) == 1000


async def test_responses_adapter_accepts_number_selector_floats() -> None:
    """Responses uses integer request values when profile values are floats."""
    create = AsyncMock(
        return_value=AsyncItems(
            SimpleNamespace(type="response.output_text.delta", delta="Done")
        )
    )
    client = SimpleNamespace(responses=SimpleNamespace(create=create))

    await _async_responses(
        client,
        AdapterChatLog(),
        "agent-id",
        {CONF_MAX_TOOL_ITERATIONS: 10.0, CONF_MAX_TOKENS: 1000.0},
    )

    assert create.await_args.kwargs["max_output_tokens"] == 1000
    assert isinstance(create.await_args.kwargs["max_output_tokens"], int)


async def test_chat_adapter_accepts_number_selector_floats() -> None:
    """Chat Completions uses integers when profile values are floats."""
    create = AsyncMock(
        return_value=AsyncItems(
            SimpleNamespace(
                usage=None,
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        delta=SimpleNamespace(content="Done", tool_calls=None),
                    )
                ],
            )
        )
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    await _async_chat_completions(
        client,
        AdapterChatLog(),
        "agent-id",
        {CONF_MAX_TOOL_ITERATIONS: 10.0, CONF_MAX_TOKENS: 1000.0},
    )

    assert create.await_args.kwargs["max_tokens"] == 1000
    assert isinstance(create.await_args.kwargs["max_tokens"], int)


async def test_responses_parallel_fragmented_tool_calls() -> None:
    """Responses item IDs are mapped to their distinct call IDs."""
    events = AsyncItems(
        SimpleNamespace(
            type="response.output_item.added",
            item=SimpleNamespace(
                type="function_call",
                id="item-a",
                call_id="call-a",
                name="tool_a",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.output_item.added",
            item=SimpleNamespace(
                type="function_call",
                id="item-b",
                call_id="call-b",
                name="tool_b",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.function_call_arguments.delta",
            item_id="item-a",
            delta='{"value":',
        ),
        SimpleNamespace(
            type="response.function_call_arguments.delta",
            item_id="item-b",
            delta='{"value":2}',
        ),
        SimpleNamespace(
            type="response.function_call_arguments.done",
            item_id="item-b",
            arguments='{"value":2}',
        ),
        SimpleNamespace(
            type="response.function_call_arguments.delta",
            item_id="item-a",
            delta="1}",
        ),
        SimpleNamespace(
            type="response.function_call_arguments.done",
            item_id="item-a",
            arguments='{"value":1}',
        ),
    )

    deltas = [delta async for delta in _responses_stream(TraceLog(), events)]
    calls = [delta["tool_calls"][0] for delta in deltas if "tool_calls" in delta]
    assert [(call.id, call.tool_name, call.tool_args) for call in calls] == [
        ("call-b", "tool_b", {"value": 2}),
        ("call-a", "tool_a", {"value": 1}),
    ]


async def test_responses_tool_call_is_emitted_only_once() -> None:
    """Providers may send both argument-done and output-item-done events."""
    item = SimpleNamespace(
        type="function_call",
        id="item-a",
        call_id="call-a",
        name="tool_a",
        arguments='{"value":1}',
    )
    events = AsyncItems(
        SimpleNamespace(type="response.output_item.added", item=item),
        SimpleNamespace(
            type="response.function_call_arguments.done",
            item_id="item-a",
            arguments='{"value":1}',
        ),
        SimpleNamespace(type="response.output_item.done", item=item),
    )

    deltas = [delta async for delta in _responses_stream(TraceLog(), events)]
    calls = [delta["tool_calls"][0] for delta in deltas if "tool_calls" in delta]

    assert [(call.id, call.tool_name, call.tool_args) for call in calls] == [
        ("call-a", "tool_a", {"value": 1})
    ]


async def test_responses_done_event_can_reference_call_id() -> None:
    """Compatible gateways may finish arguments using the provider call ID."""
    events = AsyncItems(
        SimpleNamespace(
            type="response.output_item.added",
            item=SimpleNamespace(
                type="function_call",
                id="item-a",
                call_id="call-a",
                name="tool_a",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.function_call_arguments.done",
            item_id=None,
            call_id="call-a",
            arguments='{"value":1}',
        ),
    )

    deltas = [delta async for delta in _responses_stream(TraceLog(), events)]
    call = next(delta["tool_calls"][0] for delta in deltas if "tool_calls" in delta)

    assert (call.id, call.tool_name, call.tool_args) == (
        "call-a",
        "tool_a",
        {"value": 1},
    )


async def test_chat_completions_fragmented_parallel_tool_calls() -> None:
    """Chat Completions fragments are joined by tool-call index."""
    chunks = AsyncItems(
        SimpleNamespace(
            usage=None,
            choices=[
                SimpleNamespace(
                    finish_reason=None,
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="call-a",
                                function=SimpleNamespace(
                                    name="tool_", arguments='{"value":'
                                ),
                            ),
                            SimpleNamespace(
                                index=1,
                                id="call-b",
                                function=SimpleNamespace(
                                    name="tool_b", arguments='{"value":2}'
                                ),
                            ),
                        ],
                    ),
                )
            ],
        ),
        SimpleNamespace(
            usage=None,
            choices=[
                SimpleNamespace(
                    finish_reason="tool_calls",
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                function=SimpleNamespace(name="a", arguments="1}"),
                            )
                        ],
                    ),
                )
            ],
        ),
    )

    deltas = [delta async for delta in _chat_stream(TraceLog(), chunks)]
    calls = next(delta["tool_calls"] for delta in deltas if "tool_calls" in delta)
    assert [(call.id, call.tool_name, call.tool_args) for call in calls] == [
        ("call-a", "tool_a", {"value": 1}),
        ("call-b", "tool_b", {"value": 2}),
    ]


@pytest.mark.parametrize("adapter", [_responses_stream, _chat_stream])
async def test_empty_provider_stream_is_rejected(adapter) -> None:
    """An empty provider stream must not look like a successful answer."""
    with pytest.raises(ProviderError):
        [delta async for delta in adapter(TraceLog(), AsyncItems())]
