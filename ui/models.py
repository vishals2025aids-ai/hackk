from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

JsonObject = dict[str, Any]
ComponentId = Literal[
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class HealthStatus(APIModel):
    status: str
    database: str
    redis: str


class DeploymentInfo(APIModel):
    app_version: str
    deployment_id: str
    git_commit: str
    environment: str


class IncidentState(APIModel):
    component_id: ComponentId
    failure_type: (
        Literal[
            "high_latency",
            "connection_failure",
            "cpu_saturation",
            "backend_failure",
        ]
        | None
    )
    enabled: bool
    enabled_at: datetime | None = None
    metadata: JsonObject = Field(default_factory=dict)


class TrafficResult(APIModel):
    traffic_type: Literal["orders", "products", "mixed", "cpu", "health"]
    requested: int
    completed: int
    failed: int
    status_codes: dict[str, int]
    api_instances: dict[str, int]
    duration_ms: float


class EndpointMetrics(APIModel):
    requests: float = 0
    errors: float = 0
    avg_latency_ms: float = 0


class HttpMetrics(APIModel):
    endpoints: dict[str, EndpointMetrics]
    total_requests: float
    error_rate: float


class DatabaseMetrics(APIModel):
    avg_query_ms: float
    query_errors: float


class RedisMetrics(APIModel):
    errors: float
    cache_hits: float
    cache_misses: float


class ProcessMetrics(APIModel):
    cpu_percent: float
    memory_mb: float


class MetricsSummary(APIModel):
    window: str
    http: HttpMetrics
    database: DatabaseMetrics
    redis: RedisMetrics
    process: ProcessMetrics


class MetricPoint(APIModel):
    timestamp: datetime
    value: float


class MetricsTimeSeries(APIModel):
    window_minutes: int
    step_seconds: int
    series: dict[str, list[MetricPoint]]


class Evidence(APIModel):
    source: str
    component_id: str
    finding: str


class RunbookReference(APIModel):
    title: str
    source: str


class InvestigationStats(APIModel):
    investigation_id: str
    duration_ms: float
    tool_call_count: int
    tool_calls_by_name: dict[str, int]
    tool_sequence: list[str] = Field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None


class HumanApprovalPackage(APIModel):
    incident_id: str
    root_cause: str
    failure_type: str
    affected_component: str
    confidence: float
    evidence: list[InvestigationEvidence] = Field(default_factory=list)
    impacted_components: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    potential_impact: str = ""
    validation_steps: list[str] = Field(default_factory=list)
    rollback_plan: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True
    approval_status: str = "pending"


class InvestigationResult(APIModel):
    summary: str
    root_cause: str
    confidence: float = Field(ge=0, le=1)
    affected_component: str
    affected_component_type: str
    failure_type: Literal[
        "high_latency",
        "connection_failure",
        "cpu_saturation",
        "backend_failure",
        "unknown",
    ]
    impacted_components: list[str] = Field(default_factory=list)
    evidence: list[Evidence]
    recommended_actions: list[str]
    tools_used: list[str]
    runbook_references: list[RunbookReference] = Field(default_factory=list)
    investigation_stats: InvestigationStats | None = None
    approval_package: HumanApprovalPackage | None = None


ComponentType = Literal["load_balancer", "api", "cache", "database"]
TopologyStatus = Literal["healthy", "degraded", "unhealthy"]


class TopologyNode(APIModel):
    component_id: ComponentId
    component_type: ComponentType
    display_name: str
    status: TopologyStatus
    metadata: JsonObject = Field(default_factory=dict)


class TopologyEdge(APIModel):
    source: ComponentId
    target: ComponentId
    relationship: str


class TopologyResponse(APIModel):
    nodes: list[TopologyNode]
    edges: list[TopologyEdge]

    @model_validator(mode="after")
    def validate_graph(self) -> "TopologyResponse":
        node_ids = [node.component_id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("topology contains duplicate component IDs")
        known_ids = set(node_ids)
        if any(edge.source not in known_ids or edge.target not in known_ids for edge in self.edges):
            raise ValueError("topology edge references an unknown component")
        return self


class ComponentDetail(TopologyNode):
    upstream_components: list[ComponentId]
    downstream_components: list[ComponentId]
    metrics: dict[str, float | bool | None]
