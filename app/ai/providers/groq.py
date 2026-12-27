import logging
from typing import Any

from groq import APIError, APITimeoutError, Groq

from app.ai.client import LLMProviderError, LLMResponse, LLMTimeoutError, LLMToolCall

logger = logging.getLogger(__name__)


class GroqLLMClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float,
    ) -> None:
        self._model = model
        self._client = Groq(
            api_key=api_key,
            timeout=timeout_seconds,
            max_retries=1,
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
            completion = self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                temperature=0.1,
            )
        except APITimeoutError as exc:
            raise LLMTimeoutError("The LLM provider request timed out") from exc
        except APIError as exc:
            status_code = getattr(exc, "status_code", None)
            body = getattr(exc, "body", None)
            logger.warning(
                "groq_api_error error_type=%s status_code=%s body=%s",
                type(exc).__name__,
                status_code,
                body,
            )
            raise LLMProviderError(
                f"The LLM provider request failed ({type(exc).__name__})"
            ) from exc
        except Exception as exc:
            raise LLMProviderError(
                f"The LLM provider returned an unexpected error ({type(exc).__name__})"
            ) from exc

        message = completion.choices[0].message
        tool_calls = tuple(
            LLMToolCall(
                id=tool_call.id,
                name=tool_call.function.name,
                arguments_json=tool_call.function.arguments,
            )
            for tool_call in (message.tool_calls or [])
        )
        assistant_message: dict[str, Any] = {
            "role": "assistant",
            "content": message.content,
        }
        if tool_calls:
            assistant_message["tool_calls"] = [
                {
                    "id": tool_call.id,
                    "type": "function",
                    "function": {
                        "name": tool_call.name,
                        "arguments": tool_call.arguments_json,
                    },
                }
                for tool_call in tool_calls
            ]

        usage = getattr(completion, "usage", None)
        input_tokens = getattr(usage, "prompt_tokens", None) if usage else None
        output_tokens = getattr(usage, "completion_tokens", None) if usage else None
        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            assistant_message=assistant_message,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
