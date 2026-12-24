from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class UISettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        env_ignore_empty=True,
    )

    api_base_url: str = Field(
        default="http://localhost:8080",
        validation_alias="API_BASE_URL",
    )
    evaluation_results_dir: Path = Field(
        default=Path("evaluation/results"),
        validation_alias="EVALUATION_RESULTS_DIR",
    )
    demo_mode: bool = Field(default=True, validation_alias="DEMO_MODE")
    api_timeout_seconds: float = Field(
        default=180,
        validation_alias="UI_API_TIMEOUT_SECONDS",
        ge=5,
        le=600,
    )
    investigation_timeout_seconds: float = Field(
        default=600,
        validation_alias="UI_INVESTIGATION_TIMEOUT_SECONDS",
        ge=30,
        le=900,
    )


settings = UISettings()
