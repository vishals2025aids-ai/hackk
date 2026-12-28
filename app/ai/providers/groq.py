import logging
import re
import time
from typing import Any

from groq import APIError, APITimeoutError, BadRequestError, Groq, RateLimitError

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
        max_rate_limit_retries = 2
        active_tools = list(tools)
        for attempt in range(max_rate_limit_retries + 1):
            try:
                kwargs: dict[str, Any] = {
                    "model": self._model,
                    "messages": messages,
                    "temperature": 0.1,
                }
                if active_tools:
                    kwargs["tools"] = active_tools
                    kwargs["tool_choice"] = "auto"
                else:
                    kwargs["response_format"] = {"type": "json_object"}
                completion = self._client.chat.completions.create(**kwargs)
                break
            except BadRequestError as exc:
                body = getattr(exc, "body", None)
                if active_tools and "attempted to call tool 'json'" in str(body or ""):
                    logger.warning("groq_json_tool_fallback")
                    active_tools = []
                    continue
                logger.warning(
                    "groq_api_error error_type=%s status_code=%s body=%s",
                    type(exc).__name__,
                    getattr(exc, "status_code", None),
                    body,
                )
                raise LLMProviderError(
                    f"The LLM provider request failed ({type(exc).__name__})"
                ) from exc
            except RateLimitError as exc:
                body = getattr(exc, "body", None)
                match = re.search(r"try again in ([0-9.]+)s", str(body or ""))
                retry_after = min(float(match.group(1)) + 0.5, 15.0) if match else 2.5
                if attempt < max_rate_limit_retries:
                    logger.warning(
                        "groq_rate_limit_retry attempt=%s retry_after_s=%.2f",
                        attempt + 1,
                        retry_after,
                    )
                    time.sleep(retry_after)
                    continue
                logger.warning(
                    "groq_api_error error_type=%s status_code=%s body=%s",
                    type(exc).__name__,
                    getattr(exc, "status_code", None),
                    body,
                )
                raise LLMProviderError(
                    f"The LLM provider request failed ({type(exc).__name__})"
                ) from exc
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
