from typing import Any

import httpx

from app.ai.client import LLMProviderError, LLMResponse, LLMTimeoutError, LLMToolCall


class BasetenLLMClient:
    """Baseten Chat Completions adapter behind the provider-neutral LLM contract."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={
                "Authorization": f"Api-Key {api_key}",
                "Content-Type": "application/json",
            },
            timeout=timeout_seconds,
            transport=transport,
        )

    @property
    def model_name(self) -> str:
        return self._model

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        try:
            response = self._client.post(
                "/chat/completions",
                json={
                    "model": self._model,
                    "messages": messages,
                    "tools": tools,
                    "tool_choice": "auto",
                    "parallel_tool_calls": True,
                    "temperature": 0.1,
                    "max_tokens": 4096,
                    "stream": False,
                },
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError("The LLM provider request timed out") from exc
        except httpx.HTTPError as exc:
            status_code = (
                exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            )
            suffix = f" (HTTP {status_code})" if status_code is not None else ""
            raise LLMProviderError(f"The LLM provider request failed{suffix}") from exc

        try:
            payload = response.json()
            message = payload["choices"][0]["message"]
            raw_tool_calls = message.get("tool_calls") or []
            tool_calls = tuple(
                LLMToolCall(
                    id=item["id"],
                    name=item["function"]["name"],
                    arguments_json=item["function"]["arguments"],
                )
                for item in raw_tool_calls
            )
            assistant_message: dict[str, Any] = {
                "role": "assistant",
                "content": message.get("content"),
            }
            if raw_tool_calls:
                assistant_message["tool_calls"] = raw_tool_calls
            usage = payload.get("usage") or {}
            return LLMResponse(
                content=message.get("content"),
                tool_calls=tool_calls,
                assistant_message=assistant_message,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMProviderError("The LLM provider returned an invalid response") from exc
