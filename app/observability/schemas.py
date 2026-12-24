from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MetricPoint(StrictModel):
    timestamp: datetime
    value: float


class MetricsTimeSeriesResponse(StrictModel):
    window_minutes: int = Field(ge=5, le=60)
    step_seconds: int = Field(ge=5)
    series: dict[str, list[MetricPoint]]
