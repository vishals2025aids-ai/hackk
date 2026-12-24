from types import SimpleNamespace
from typing import Any

from app.ai.providers.groq import GroqLLMClient


class FakeCompletions:
    def __init__(self) -> None:
        self.arguments: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.arguments = kwargs
        tool_call = SimpleNamespace(
            id="call-groq-1",
            function=SimpleNamespace(
                name="get_service_health",
                arguments="{}",
            ),
        )
        message = SimpleNamespace(content=None, tool_calls=[tool_call])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=SimpleNamespace(prompt_tokens=42, completion_tokens=7),
        )


def test_groq_adapter_maps_sdk_response_to_neutral_contract() -> None:
    adapter = GroqLLMClient(
        api_key="unit-test-key",
        model="configured-test-model",
        timeout_seconds=5,
    )
    fake_completions = FakeCompletions()
    adapter._client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=fake_completions)
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_service_health",
                "description": "Health",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]

    response = adapter.complete(
        [{"role": "user", "content": "Investigate latency"}],
        tools,
    )

    assert adapter.model_name == "configured-test-model"
    assert fake_completions.arguments["model"] == "configured-test-model"
    assert fake_completions.arguments["tools"] == tools
    assert response.tool_calls[0].name == "get_service_health"
    assert response.tool_calls[0].arguments_json == "{}"
    assert response.assistant_message["tool_calls"][0]["id"] == "call-groq-1"
    assert response.input_tokens == 42
    assert response.output_tokens == 7
