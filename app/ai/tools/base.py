from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from app.ai.schemas import ToolName


class ToolError(Exception):
    pass


class UnknownToolError(ToolError):
    pass


class InvalidToolArgumentsError(ToolError):
    pass


class ToolExecutionError(ToolError):
    pass


class EmptyToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class ToolSpec:
    name: ToolName
    description: str
    arguments_model: type[BaseModel]
    handler: Callable[[BaseModel], dict[str, Any]]

    def definition(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.arguments_model.model_json_schema(),
            },
        }


class ToolRegistry:
    def __init__(self, specs: list[ToolSpec]) -> None:
        self._specs = {spec.name: spec for spec in specs}

    @property
    def definitions(self) -> list[dict[str, Any]]:
        return [spec.definition() for spec in self._specs.values()]

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self._specs)

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        spec = self._specs.get(name)  # type: ignore[arg-type]
        if spec is None:
            raise UnknownToolError(f"Unknown investigation tool: {name}")
        try:
            validated_arguments = spec.arguments_model.model_validate(arguments)
        except ValidationError as exc:
            raise InvalidToolArgumentsError(
                f"Invalid arguments for investigation tool: {name}"
            ) from exc
        return spec.handler(validated_arguments)
