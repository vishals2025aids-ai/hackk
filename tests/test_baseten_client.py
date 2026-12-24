import json

import httpx
import pytest

from app.ai.client import LLMProviderError, LLMTimeoutError
from app.ai.providers.baseten import BasetenLLMClient


def _adapter(handler: httpx.MockTransport) -> BasetenLLMClient:
    return BasetenLLMClient(
        api_key="unit-test-key",
        model="moonshotai/Kimi-K3",
        base_url="https://inference.test/v1",
        timeout_seconds=5,
        transport=handler,
    )


def test_baseten_adapter_maps_tool_response_to_neutral_contract() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        assert request.headers["Authorization"] == "Api-Key unit-test-key"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-kimi-1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_topology",
                                        "arguments": "{}",
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 51, "completion_tokens": 8},
            },
        )

    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_topology",
                "description": "Topology",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    adapter = _adapter(httpx.MockTransport(handler))

    response = adapter.complete(
        [{"role": "user", "content": "Investigate latency"}],
        tools,
    )

    assert adapter.model_name == "moonshotai/Kimi-K3"
    assert captured["model"] == "moonshotai/Kimi-K3"
    assert captured["tools"] == tools
    assert captured["stream"] is False
    assert response.tool_calls[0].name == "get_topology"
    assert response.tool_calls[0].arguments_json == "{}"
    assert response.assistant_message["tool_calls"][0]["id"] == "call-kimi-1"
    assert response.input_tokens == 51
    assert response.output_tokens == 8


def test_baseten_adapter_hides_provider_error_body() -> None:
    adapter = _adapter(
        httpx.MockTransport(lambda _: httpx.Response(401, json={"error": "secret provider detail"}))
    )

    with pytest.raises(LLMProviderError, match="HTTP 401") as error:
        adapter.complete([], [])

    assert "secret provider detail" not in str(error.value)


def test_baseten_adapter_maps_timeout() -> None:
    def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    adapter = _adapter(httpx.MockTransport(timeout))

    with pytest.raises(LLMTimeoutError):
        adapter.complete([], [])
