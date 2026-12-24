from typing import Literal

from pydantic import BaseModel

HealthState = Literal["healthy", "unhealthy", "unknown"]


class HealthResponse(BaseModel):
    status: HealthState
    database: HealthState
    redis: HealthState
    instance_id: str
    component_id: str
    database_node: str


class ComponentHealthResponse(BaseModel):
    status: HealthState
    observed_by: str
    components: dict[str, HealthState]
