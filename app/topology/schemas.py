from typing import Any, Literal

from pydantic import BaseModel, Field

ComponentType = Literal["load_balancer", "api", "cache", "database"]
TopologyStatus = Literal["healthy", "degraded", "unhealthy"]


class TopologyNode(BaseModel):
    component_id: str
    component_type: ComponentType
    display_name: str
    status: TopologyStatus
    metadata: dict[str, Any] = Field(default_factory=dict)


class TopologyEdge(BaseModel):
    source: str
    target: str
    relationship: str


class TopologyResponse(BaseModel):
    nodes: list[TopologyNode]
    edges: list[TopologyEdge]


class ComponentDetail(TopologyNode):
    upstream_components: list[str]
    downstream_components: list[str]
    metrics: dict[str, float | bool | None]
