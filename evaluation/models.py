from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ComponentLabel = Literal[
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
    "unknown",
]
FailureLabel = Literal[
    "high_latency",
    "connection_failure",
    "cpu_saturation",
    "backend_failure",
    "unknown",
]
ScenarioCategory = Literal["database", "redis", "api", "load_balancer", "healthy", "ambiguous"]
TrafficType = Literal["orders", "products", "mixed", "cpu", "health"]

COMPONENT_LABELS: tuple[ComponentLabel, ...] = (
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
    "unknown",
)
FAILURE_LABELS: tuple[FailureLabel, ...] = (
    "high_latency",
    "connection_failure",
    "cpu_saturation",
    "backend_failure",
    "unknown",
)
ExcludeUnknownComponent = Literal[
    "load-balancer", "api-1", "api-2", "redis-1", "db-1", "db-2", "db-3"
]
ExcludeUnknownFailure = Literal[
    "high_latency", "connection_failure", "cpu_saturation", "backend_failure"
]

_SUPPORTED_FAILURES: dict[str, set[str]] = {
    "load-balancer": {"backend_failure"},
    "api-1": {"cpu_saturation", "high_latency"},
    "api-2": {"cpu_saturation", "high_latency"},
    "redis-1": {"high_latency", "connection_failure"},
    "db-1": {"high_latency", "connection_failure"},
    "db-2": {"high_latency", "connection_failure"},
    "db-3": {"high_latency", "connection_failure"},
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IncidentConfiguration(StrictModel):
    component_id: ExcludeUnknownComponent
    failure_type: ExcludeUnknownFailure

    @model_validator(mode="after")
    def validate_supported_pair(self) -> "IncidentConfiguration":
        if self.failure_type not in _SUPPORTED_FAILURES[self.component_id]:
            raise ValueError(f"{self.failure_type} is not supported for {self.component_id}")
        return self


class TrafficDefinition(StrictModel):
    type: TrafficType
    requests: int = Field(ge=1, le=200)
    concurrency: int = Field(default=1, ge=1, le=20)


class EvaluationScenario(StrictModel):
    scenario_id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=80)
    name: str = Field(min_length=3, max_length=200)
    category: ScenarioCategory
    alert: str = Field(min_length=10, max_length=2_000)
    expected_component: ComponentLabel
    expected_failure_type: FailureLabel
    incident: IncidentConfiguration | None
    traffic: TrafficDefinition
    expected_impacted_components: list[ExcludeUnknownComponent] = Field(
        default_factory=list, max_length=7
    )
    expected_signals: list[str] = Field(min_length=1, max_length=12)
    severity: Literal["low", "medium", "high"]
    telemetry_wait_seconds: float | None = Field(default=None, ge=0, le=30)

    @model_validator(mode="after")
    def validate_ground_truth(self) -> "EvaluationScenario":
        unknown_case = self.category in {"healthy", "ambiguous"}
        if unknown_case:
            if self.expected_component != "unknown" or self.expected_failure_type != "unknown":
                raise ValueError("Healthy and ambiguous scenarios must expect unknown/unknown")
            if self.incident is not None:
                raise ValueError("Healthy and ambiguous scenarios cannot inject an incident")
        else:
            if self.incident is None:
                raise ValueError("Failure scenarios require an incident configuration")
            if (
                self.incident.component_id != self.expected_component
                or self.incident.failure_type != self.expected_failure_type
            ):
                raise ValueError("Incident configuration must match hidden ground truth")
        if len(self.expected_impacted_components) != len(set(self.expected_impacted_components)):
            raise ValueError("Expected impacted components must be unique")
        if self.expected_component in self.expected_impacted_components:
            raise ValueError("The root-cause component cannot be listed as impacted")
        return self


class ScenarioResult(StrictModel):
    run_id: str
    scenario_id: str
    investigation_id: str
    ai_investigation_id: str | None = None
    category: ScenarioCategory
    rag_enabled: bool
    expected_component: ComponentLabel
    predicted_component: ComponentLabel
    component_correct: bool
    expected_failure_type: FailureLabel
    predicted_failure_type: FailureLabel
    failure_type_correct: bool
    full_diagnosis_correct: bool
    expected_impacted_components: list[str]
    predicted_impacted_components: list[str]
    impacted_component_precision: float | None = Field(default=None, ge=0, le=1)
    impacted_component_recall: float | None = Field(default=None, ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    recommendation_score: float = Field(ge=0, le=1)
    investigation_duration_ms: float = Field(ge=0)
    tool_call_count: int = Field(ge=0)
    tool_calls_by_name: dict[str, int]
    tools_used: list[str]
    tool_sequence: list[str]
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    estimated_cost: float | None = Field(default=None, ge=0)
    high_confidence_failure: bool
    alert: str
    evidence: list[dict[str, Any]]
    runbook_references: list[dict[str, str]]
    recommendations: list[str]
    error: str | None = None
    contaminated: bool = False
    contamination_reason: str | None = None


class EvaluationRun(StrictModel):
    run_id: str
    rag_enabled: bool
    results: list[ScenarioResult]
    contaminated: bool = False
    aborted: bool = False
    planned_scenarios: int
