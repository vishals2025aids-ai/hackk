from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class IncidentType(StrEnum):
    """Legacy labels retained only for the unchanged evaluation framework."""

    SLOW_DATABASE = "slow_database"
    REDIS_FAILURE = "redis_failure"
    CPU_SATURATION = "cpu_saturation"


class FailureType(StrEnum):
    HIGH_LATENCY = "high_latency"
    CONNECTION_FAILURE = "connection_failure"
    CPU_SATURATION = "cpu_saturation"
    BACKEND_FAILURE = "backend_failure"


SUPPORTED_FAILURES: dict[str, tuple[FailureType, ...]] = {
    "load-balancer": (FailureType.BACKEND_FAILURE,),
    "api-1": (FailureType.CPU_SATURATION, FailureType.HIGH_LATENCY),
    "api-2": (FailureType.CPU_SATURATION, FailureType.HIGH_LATENCY),
    "redis-1": (FailureType.HIGH_LATENCY, FailureType.CONNECTION_FAILURE),
    "db-1": (FailureType.HIGH_LATENCY, FailureType.CONNECTION_FAILURE),
    "db-2": (FailureType.HIGH_LATENCY, FailureType.CONNECTION_FAILURE),
    "db-3": (FailureType.HIGH_LATENCY, FailureType.CONNECTION_FAILURE),
}


class IncidentState(BaseModel):
    component_id: str
    failure_type: FailureType | None
    enabled: bool
    enabled_at: datetime | None
    metadata: dict[str, Any] = Field(default_factory=dict)


class IncidentEnableRequest(BaseModel):
    component_id: str
    failure_type: FailureType


class IncidentDisableRequest(BaseModel):
    component_id: str


class CpuWorkloadResponse(BaseModel):
    incident_enabled: bool
    iterations: int
    checksum: str | None
    duration_ms: float


class TrafficRequest(BaseModel):
    traffic_type: str = Field(pattern=r"^(orders|products|mixed|cpu|health)$")
    request_count: int = Field(default=20, ge=1, le=200)
    concurrency: int = Field(default=3, ge=1, le=20)


class TrafficResponse(BaseModel):
    traffic_type: str
    requested: int
    completed: int
    failed: int
    status_codes: dict[str, int]
    api_instances: dict[str, int]
    duration_ms: float
