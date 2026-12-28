from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ToolName = Literal[
    "get_topology",
    "get_component_health",
    "get_component_metrics",
    "compare_components",
    "get_recent_logs",
    "get_request_trace",
    "get_deployment_info",
    "search_runbooks",
    "get_service_health",
    "get_recent_metrics",
]

ComponentId = Literal[
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
]
AffectedComponent = Literal[
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
    "unknown",
]
AffectedComponentType = Literal["load_balancer", "api", "cache", "database", "unknown"]
TimeWindow = Literal["1m", "5m", "15m", "30m"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RootCause(StrEnum):
    """Compatibility labels consumed by the unchanged Phase 7 evaluation runner."""

    SLOW_DATABASE = "slow_database"
    REDIS_FAILURE = "redis_failure"
    CPU_SATURATION = "cpu_saturation"
    UNKNOWN = "unknown"


class DiagnosisFailureType(StrEnum):
    HIGH_LATENCY = "high_latency"
    CONNECTION_FAILURE = "connection_failure"
    CPU_SATURATION = "cpu_saturation"
    BACKEND_FAILURE = "backend_failure"
    UNKNOWN = "unknown"


class EvidenceSource(StrEnum):
    HEALTH = "health"
    TOPOLOGY = "topology"
    METRICS = "metrics"
    LOGS = "logs"
    TRACE = "trace"
    DEPLOYMENT = "deployment"


class InvestigationRequest(StrictModel):
    incident: str = Field(min_length=10, max_length=2_000)


class InvestigationEvidence(StrictModel):
    source: EvidenceSource
    component_id: AffectedComponent
    finding: str = Field(min_length=1, max_length=1_000)


class RunbookReference(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=500)


class InvestigationStats(StrictModel):
    investigation_id: str = Field(min_length=36, max_length=36)
    duration_ms: float = Field(ge=0)
    tool_call_count: int = Field(ge=0)
    tool_calls_by_name: dict[str, int]
    tool_sequence: list[str] = Field(default_factory=list)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


_COMPONENT_TYPES: dict[str, str] = {
    "load-balancer": "load_balancer",
    "api-1": "api",
    "api-2": "api",
    "redis-1": "cache",
    "db-1": "database",
    "db-2": "database",
    "db-3": "database",
    "unknown": "unknown",
}


class HumanApprovalPackage(StrictModel):
    incident_id: str = Field(min_length=1, max_length=128)
    root_cause: RootCause
    failure_type: DiagnosisFailureType
    affected_component: AffectedComponent
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[InvestigationEvidence] = Field(max_length=20)
    impacted_components: list[ComponentId] = Field(default_factory=list, max_length=7)
    recommended_actions: list[str] = Field(max_length=10)
    risks: list[str] = Field(min_length=1, max_length=10)
    potential_impact: str = Field(min_length=1, max_length=1_000)
    validation_steps: list[str] = Field(min_length=1, max_length=10)
    rollback_plan: list[str] = Field(min_length=1, max_length=10)
    requires_human_approval: Literal[True] = True
    approval_status: Literal["pending"] = "pending"


class InvestigationResponse(StrictModel):
    summary: str = Field(min_length=1, max_length=2_000)
    affected_component: AffectedComponent
    affected_component_type: AffectedComponentType
    failure_type: DiagnosisFailureType
    confidence: float = Field(ge=0.0, le=1.0)
    impacted_components: list[ComponentId] = Field(default_factory=list, max_length=7)
    evidence: list[InvestigationEvidence] = Field(max_length=20)
    recommended_actions: list[str] = Field(max_length=10)
    tools_used: list[ToolName] = Field(max_length=10)
    runbook_references: list[RunbookReference] = Field(default_factory=list, max_length=10)
    root_cause: RootCause = RootCause.UNKNOWN
    investigation_stats: InvestigationStats | None = None
    approval_package: HumanApprovalPackage | None = None

    @model_validator(mode="after")
    def validate_and_derive_compatibility(self) -> "InvestigationResponse":
        expected_type = _COMPONENT_TYPES[self.affected_component]
        if self.affected_component_type != expected_type:
            raise ValueError("affected_component_type does not match affected_component")
        if len(self.impacted_components) != len(set(self.impacted_components)):
            raise ValueError("impacted_components must be unique")
        if self.affected_component in self.impacted_components:
            raise ValueError("root-cause component cannot also be listed as impacted")

        legacy = RootCause.UNKNOWN
        if self.failure_type == DiagnosisFailureType.CPU_SATURATION:
            legacy = RootCause.CPU_SATURATION
        elif self.affected_component_type == "database" and self.failure_type in {
            DiagnosisFailureType.HIGH_LATENCY,
            DiagnosisFailureType.CONNECTION_FAILURE,
        }:
            legacy = RootCause.SLOW_DATABASE
        elif self.affected_component == "redis-1" and self.failure_type in {
            DiagnosisFailureType.HIGH_LATENCY,
            DiagnosisFailureType.CONNECTION_FAILURE,
        }:
            legacy = RootCause.REDIS_FAILURE
        object.__setattr__(self, "root_cause", legacy)
        return self
