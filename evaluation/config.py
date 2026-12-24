from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class EvaluationSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        env_ignore_empty=True,
    )

    api_url: str = Field(default="http://localhost:8080", validation_alias="EVAL_API_URL")
    scenario_limit: int = Field(default=30, validation_alias="EVAL_SCENARIOS", ge=1, le=100)
    rag_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("EVAL_RAG_ENABLED", "RAG_ENABLED"),
    )
    output_dir: Path = Field(default=Path("evaluation/results"), validation_alias="EVAL_OUTPUT_DIR")
    scenarios_dir: Path = Field(
        default=Path("evaluation/scenarios"), validation_alias="EVAL_SCENARIOS_DIR"
    )
    isolation_wait_seconds: float = Field(
        default=5.0, validation_alias="EVAL_ISOLATION_WAIT_SECONDS", ge=0, le=30
    )
    telemetry_wait_seconds: float = Field(
        default=6.0, validation_alias="EVAL_TELEMETRY_WAIT_SECONDS", ge=0, le=30
    )
    recovery_wait_seconds: float = Field(
        default=2.0, validation_alias="EVAL_RECOVERY_WAIT_SECONDS", ge=0, le=30
    )
    request_timeout_seconds: float = Field(
        default=180.0, validation_alias="EVAL_REQUEST_TIMEOUT_SECONDS", ge=10, le=600
    )
    input_cost_per_million: float | None = Field(
        default=None, validation_alias="LLM_INPUT_COST_PER_MILLION", ge=0
    )
    output_cost_per_million: float | None = Field(
        default=None, validation_alias="LLM_OUTPUT_COST_PER_MILLION", ge=0
    )
