from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
from groq import BadRequestError

from app.ai.providers.groq import GroqLLMClient


def _fake_completion(content: str) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=None)
    choice = SimpleNamespace(message=message)
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=50)
    return SimpleNamespace(choices=[choice], usage=usage)


def test_final_synthesis_disables_tools_and_uses_json_response_format() -> None:
    client = GroqLLMClient(api_key="test-key", model="openai/gpt-oss-120b", timeout_seconds=30.0)
    mock_create = MagicMock(return_value=_fake_completion('{"summary":"ok"}'))
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create)))

    result = client.complete([{"role": "user", "content": "diagnose"}], [])

    assert result.content == '{"summary":"ok"}'
    assert result.tool_calls == ()
    call_kwargs = mock_create.call_args.kwargs
    assert "tools" not in call_kwargs
    assert "tool_choice" not in call_kwargs
    assert call_kwargs["response_format"] == {"type": "json_object"}


def test_json_tool_fallback_retries_without_tools() -> None:
    client = GroqLLMClient(api_key="test-key", model="openai/gpt-oss-120b", timeout_seconds=30.0)
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx.Response(400, request=request)
    err = BadRequestError(
        "Tool call validation failed: attempted to call tool 'json' which was not in request.tools",
        response=response,
        body={"error": {"message": "attempted to call tool 'json' which was not in request.tools"}},
    )
    mock_create = MagicMock(side_effect=[err, _fake_completion('{"summary":"recovered"}')])
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create)))

    dummy_tools = [{"type": "function", "function": {"name": "get_topology", "parameters": {}}}]
    result = client.complete([{"role": "user", "content": "diagnose"}], dummy_tools)

    assert result.content == '{"summary":"recovered"}'
    assert mock_create.call_count == 2
    assert "tools" in mock_create.call_args_list[0].kwargs
    assert "tools" not in mock_create.call_args_list[1].kwargs
    assert mock_create.call_args_list[1].kwargs["response_format"] == {"type": "json_object"}
