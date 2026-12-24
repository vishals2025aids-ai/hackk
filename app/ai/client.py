from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(Exception):
    pass


class MissingLLMConfigurationError(LLMError):
    pass


class LLMProviderError(LLMError):
    pass


class LLMTimeoutError(LLMProviderError):
    pass


@dataclass(frozen=True)
class LLMToolCall:
    id: str
    name: str
    arguments_json: str


@dataclass(frozen=True)
class LLMResponse:
    content: str | None
    tool_calls: tuple[LLMToolCall, ...]
    assistant_message: dict[str, Any]
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMClient(Protocol):
    @property
    def model_name(self) -> str: ...

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse: ...
