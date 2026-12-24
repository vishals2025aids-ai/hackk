import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.ai.schemas import InvestigationResponse
from app.ai.tools.logs import RecentLogsArguments, get_recent_logs
from app.ai.tools.metrics import _window_from_start
from app.observability.logging import recent_log_store
from evaluation.config import EvaluationSettings
from evaluation.dataset import load_scenarios, smoke_scenarios
from evaluation.errors import EvaluationInvestigationError
from evaluation.models import EvaluationRun, EvaluationScenario, ScenarioResult
from evaluation.reporting import build_rag_comparison, render_markdown_report, write_run_outputs
from evaluation.run import _initialize_run
from evaluation.runner import EvaluationRunner
from evaluation.scoring import (
    aggregate_results,
    component_confusion_matrix,
    failure_confusion_matrix,
    score_recommendations,
)
from evaluation.target import HttpEvaluationTarget


def _scenario(
    component: str = "db-2",
    failure_type: str = "high_latency",
) -> EvaluationScenario:
    unknown = component == "unknown"
    return EvaluationScenario.model_validate(
        {
            "scenario_id": "private_label_001",
            "name": "Private labeled scenario",
            "category": "healthy" if unknown else "database",
            "alert": "Orders are slower than expected. Investigate the runtime evidence.",
            "expected_component": component,
            "expected_failure_type": failure_type,
            "incident": None
            if unknown
            else {"component_id": component, "failure_type": failure_type},
            "traffic": {"type": "orders", "requests": 1, "concurrency": 1},
            "expected_impacted_components": [] if unknown else ["api-1", "api-2"],
            "expected_signals": ["private expected signal"],
            "severity": "low",
        }
    )


def _diagnosis(
    component: str = "db-2",
    failure_type: str = "high_latency",
    *,
    confidence: float = 0.8,
) -> InvestigationResponse:
    component_type = (
        "unknown"
        if component == "unknown"
        else "database"
        if component.startswith("db-")
        else "api"
        if component.startswith("api-")
        else "cache"
        if component == "redis-1"
        else "load_balancer"
    )
    return InvestigationResponse.model_validate(
        {
            "summary": "Node-level telemetry changed from its peers.",
            "confidence": confidence,
            "affected_component": component,
            "affected_component_type": component_type,
            "failure_type": failure_type,
            "impacted_components": []
            if component == "unknown"
            else [item for item in ["api-1", "api-2"] if item != component],
            "evidence": [
                {"source": "metrics", "component_id": component, "finding": "Telemetry changed."}
            ],
            "recommended_actions": [
                "Inspect slow query workload and resource pressure.",
                "Route traffic away from the affected node.",
            ],
            "tools_used": ["get_component_metrics", "compare_components"],
            "runbook_references": [],
            "investigation_stats": {
                "investigation_id": "00000000-0000-4000-8000-000000000001",
                "duration_ms": 1234.5,
                "tool_call_count": 3,
                "tool_calls_by_name": {"get_component_metrics": 2, "compare_components": 1},
                "tool_sequence": [
                    "get_component_metrics",
                    "compare_components",
                    "get_component_metrics",
                ],
                "input_tokens": 100,
                "output_tokens": 25,
            },
        }
    )


class FakeTarget:
    def __init__(self, diagnosis: InvestigationResponse, *, fail_cleanup: bool = False) -> None:
        self.diagnosis = diagnosis
        self.fail_cleanup = fail_cleanup
        self.alerts: list[str] = []
        self.rag_modes: list[bool] = []
        self.incidents: list[dict] = []
        self.reset_count = 0
        self.verify_count = 0
        self.warm_up_count = 0

    def reset(self) -> None:
        self.reset_count += 1

    def verify_healthy(self) -> None:
        self.verify_count += 1
        if self.fail_cleanup and self.verify_count >= 4:
            raise RuntimeError("component did not recover")

    def warm_up(self) -> None:
        self.warm_up_count += 1

    def enable_incident(self, incident) -> None:
        self.incidents.append(incident.model_dump())

    def disable_incident(self, _) -> None:
        pass

    def generate_traffic(self, _) -> None:
        pass

    def investigate(
        self,
        alert: str,
        *,
        investigation_id: str,
        rag_enabled: bool,
        telemetry_started_at: datetime,
    ) -> InvestigationResponse:
        assert len(investigation_id) == 36
        assert telemetry_started_at.tzinfo is not None
        self.alerts.append(alert)
        self.rag_modes.append(rag_enabled)
        return self.diagnosis


def _result(
    scenario_id: str,
    expected_component: str,
    expected_failure: str,
    predicted_component: str,
    predicted_failure: str,
    *,
    confidence: float = 0.8,
) -> ScenarioResult:
    component_correct = expected_component == predicted_component
    failure_correct = expected_failure == predicted_failure
    full_correct = component_correct and failure_correct
    return ScenarioResult.model_validate(
        {
            "run_id": "run_test",
            "scenario_id": scenario_id,
            "investigation_id": "00000000-0000-4000-8000-000000000002",
            "category": "healthy" if expected_component == "unknown" else "database",
            "rag_enabled": True,
            "expected_component": expected_component,
            "predicted_component": predicted_component,
            "component_correct": component_correct,
            "expected_failure_type": expected_failure,
            "predicted_failure_type": predicted_failure,
            "failure_type_correct": failure_correct,
            "full_diagnosis_correct": full_correct,
            "expected_impacted_components": [],
            "predicted_impacted_components": [],
            "impacted_component_precision": 1.0,
            "impacted_component_recall": 1.0,
            "confidence": confidence,
            "recommendation_score": 0.5,
            "investigation_duration_ms": 1000,
            "tool_call_count": 2,
            "tool_calls_by_name": {"get_component_metrics": 2},
            "tools_used": ["get_component_metrics"],
            "tool_sequence": ["get_component_metrics", "get_component_metrics"],
            "input_tokens": 100,
            "output_tokens": 20,
            "total_tokens": 120,
            "high_confidence_failure": confidence > 0.85 and not full_correct,
            "alert": "Investigate representative latency evidence.",
            "evidence": [{"source": "metrics", "finding": "Representative evidence"}],
            "runbook_references": [],
            "recommendations": ["Collect more evidence."],
        }
    )


def test_scenario_loading_and_smoke_selection() -> None:
    scenarios = load_scenarios(Path("evaluation/scenarios"))
    assert len(scenarios) == 30
    assert len({scenario.scenario_id for scenario in scenarios}) == 30
    assert [scenario.scenario_id for scenario in smoke_scenarios(scenarios)] == [
        "db2_latency_001",
        "redis_connection_001",
        "api1_cpu_001",
        "healthy_001",
    ]
    pairs = {
        (scenario.expected_component, scenario.expected_failure_type) for scenario in scenarios
    }
    for pair in (
        ("db-1", "high_latency"),
        ("db-2", "connection_failure"),
        ("db-3", "high_latency"),
        ("redis-1", "connection_failure"),
        ("api-1", "cpu_saturation"),
        ("api-2", "high_latency"),
        ("load-balancer", "backend_failure"),
        ("unknown", "unknown"),
    ):
        assert pair in pairs


def test_hidden_ground_truth_is_not_passed_to_investigator() -> None:
    scenario = _scenario()
    target = FakeTarget(_diagnosis())
    run = EvaluationRunner(
        target,
        rag_enabled=False,
        isolation_wait_seconds=0,
        telemetry_wait_seconds=0,
        recovery_wait_seconds=0,
        sleeper=lambda _: None,
        progress=lambda _: None,
    ).run([scenario])

    assert target.alerts == [scenario.alert]
    ai_facing_payload = json.dumps({"incident": target.alerts[0]})
    for forbidden in (
        "expected_component",
        "expected_failure_type",
        "incident configuration",
        "active injected failure",
        "evaluation label",
        "private expected signal",
        scenario.scenario_id,
    ):
        assert forbidden not in ai_facing_payload
    assert target.incidents == [{"component_id": "db-2", "failure_type": "high_latency"}]
    assert target.rag_modes == [False]
    assert run.results[0].full_diagnosis_correct is True
    assert target.warm_up_count == 1


def test_http_ai_boundary_body_contains_only_alert() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_diagnosis().model_dump(mode="json"))

    target = HttpEvaluationTarget("http://test", 10)
    target._client.close()  # noqa: SLF001 - test replaces transport at the HTTP boundary
    target._client = httpx.Client(  # noqa: SLF001
        base_url="http://test", transport=httpx.MockTransport(handler)
    )
    try:
        target.investigate(
            "Orders are slower than expected. Investigate runtime evidence.",
            investigation_id="00000000-0000-4000-8000-000000000099",
            rag_enabled=True,
            telemetry_started_at=datetime.now(UTC),
        )
    finally:
        target.close()

    body = json.loads(requests[0].content)
    assert body == {"incident": "Orders are slower than expected. Investigate runtime evidence."}
    serialized = requests[0].content.decode() + json.dumps(dict(requests[0].headers))
    for forbidden in (
        "expected_component",
        "expected_failure_type",
        "component_id",
        "failure_type",
        "expected_signals",
        "active_failure",
    ):
        assert forbidden not in serialized


def test_http_target_exposes_terminal_provider_status_without_labels() -> None:
    target = HttpEvaluationTarget("http://test", 10)
    target._client.close()  # noqa: SLF001
    target._client = httpx.Client(  # noqa: SLF001
        base_url="http://test",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                502,
                json={"detail": "The LLM provider request failed (HTTP 402)"},
            )
        ),
    )
    try:
        with pytest.raises(EvaluationInvestigationError) as captured:
            target.investigate(
                "Orders are slower than expected. Investigate runtime evidence.",
                investigation_id="00000000-0000-4000-8000-000000000099",
                rag_enabled=True,
                telemetry_started_at=datetime.now(UTC),
            )
    finally:
        target.close()
    assert captured.value.provider_status_code == 402
    assert captured.value.abort_evaluation is True


def test_partial_scoring_cost_and_tool_sequence() -> None:
    result = (
        EvaluationRunner(
            FakeTarget(_diagnosis("db-2", "connection_failure", confidence=0.9)),
            rag_enabled=True,
            isolation_wait_seconds=0,
            telemetry_wait_seconds=0,
            recovery_wait_seconds=0,
            input_cost_per_million=1.0,
            output_cost_per_million=2.0,
            sleeper=lambda _: None,
            progress=lambda _: None,
        )
        .run([_scenario()])
        .results[0]
    )

    assert result.component_correct is True
    assert result.failure_type_correct is False
    assert result.full_diagnosis_correct is False
    assert result.high_confidence_failure is True
    assert result.tool_sequence[1] == "compare_components"
    assert result.total_tokens == 125
    assert result.estimated_cost == 0.00015


def test_execution_error_cannot_earn_unknown_credit_or_false_positive() -> None:
    class FailingTarget(FakeTarget):
        def investigate(self, *args, **kwargs):
            raise RuntimeError("bounded investigation failed")

    result = (
        EvaluationRunner(
            FailingTarget(_diagnosis("unknown", "unknown")),
            rag_enabled=False,
            isolation_wait_seconds=0,
            telemetry_wait_seconds=0,
            recovery_wait_seconds=0,
            sleeper=lambda _: None,
            progress=lambda _: None,
        )
        .run([_scenario("unknown", "unknown")])
        .results[0]
    )
    summary = aggregate_results("error", False, [result])

    assert result.component_correct is False
    assert result.failure_type_correct is False
    assert result.full_diagnosis_correct is False
    assert summary["unknown_accuracy"] == 0.0
    assert summary["false_positive_diagnoses"] == 0


def test_terminal_provider_error_checkpoints_and_stops_immediately() -> None:
    class ExhaustedTarget(FakeTarget):
        def investigate(self, *args, **kwargs):
            raise EvaluationInvestigationError(
                "Backend returned HTTP 502: provider failed (HTTP 402)",
                gateway_status_code=502,
                provider_status_code=402,
            )

    checkpoints: list[EvaluationRun] = []
    run = EvaluationRunner(
        ExhaustedTarget(_diagnosis()),
        rag_enabled=True,
        isolation_wait_seconds=0,
        telemetry_wait_seconds=0,
        recovery_wait_seconds=0,
        sleeper=lambda _: None,
        progress=lambda _: None,
        checkpoint=checkpoints.append,
    ).run([_scenario(), _scenario().model_copy(update={"scenario_id": "second_001"})])

    assert run.aborted is True
    assert len(run.results) == 1
    assert "HTTP 402" in (run.results[0].error or "")
    assert checkpoints[-1].aborted is True


def test_resume_retains_completed_results_and_retries_errors(tmp_path: Path) -> None:
    first = _result("first_001", "db-2", "high_latency", "db-2", "high_latency")
    failed = _result("second_001", "db-2", "high_latency", "unknown", "unknown").model_copy(
        update={"error": "EvaluationInvestigationError: HTTP 402"}
    )
    run = EvaluationRun(
        run_id="run_resume",
        rag_enabled=True,
        results=[first, failed],
        aborted=True,
        planned_scenarios=2,
    )
    run_directory, _ = write_run_outputs(run, tmp_path)
    scenarios = [
        _scenario().model_copy(update={"scenario_id": "first_001"}),
        _scenario().model_copy(update={"scenario_id": "second_001"}),
    ]

    run_id, selected_directory, retained = _initialize_run(
        run_directory,
        EvaluationSettings(_env_file=None),
        scenarios,
    )

    assert run_id == "run_resume"
    assert selected_directory == run_directory.resolve()
    assert [result.scenario_id for result in retained] == ["first_001"]


@pytest.mark.parametrize(
    ("component", "failure", "recommendations", "expected"),
    [
        (
            "db-2",
            "high_latency",
            ["Inspect slow query workload and resource pressure; route traffic away."],
            1.0,
        ),
        (
            "redis-1",
            "connection_failure",
            ["Verify Redis availability and connection errors, then validate fallback."],
            1.0,
        ),
        (
            "api-1",
            "cpu_saturation",
            ["Profile the CPU-heavy workload and rebalance traffic."],
            1.0,
        ),
        (
            "load-balancer",
            "backend_failure",
            ["Inspect backend health and remove the unhealthy backend from Nginx routing."],
            1.0,
        ),
        ("unknown", "unknown", ["Collect more evidence before concluding."], 1.0),
    ],
)
def test_recommendation_scoring(
    component: str, failure: str, recommendations: list[str], expected: float
) -> None:
    assert score_recommendations(component, failure, recommendations) == expected


def test_component_failure_unknown_and_confusion_metrics() -> None:
    results = [
        _result("full", "db-2", "high_latency", "db-2", "high_latency", confidence=0.9),
        _result(
            "partial",
            "redis-1",
            "connection_failure",
            "redis-1",
            "high_latency",
            confidence=0.8,
        ),
        _result("healthy", "unknown", "unknown", "unknown", "unknown", confidence=0.3),
        _result("false-positive", "unknown", "unknown", "api-1", "high_latency", confidence=0.9),
    ]
    summary = aggregate_results("run_test", True, results)
    component_matrix = component_confusion_matrix(results)
    failure_matrix = failure_confusion_matrix(results)

    assert summary["component_accuracy"] == 0.75
    assert summary["failure_type_accuracy"] == 0.5
    assert summary["full_diagnosis_accuracy"] == 0.5
    assert summary["unknown_accuracy"] == 0.5
    assert summary["false_positive_diagnoses"] == 1
    assert summary["confidence"]["average_correct_full_diagnosis"] == 0.6
    assert summary["confidence"]["average_incorrect_diagnosis"] == 0.85
    assert summary["confidence"]["high_confidence_failure_count"] == 1
    assert component_matrix["unknown"]["api-1"] == 1
    assert failure_matrix["connection_failure"]["high_latency"] == 1
    assert summary["latency_ms"]["min"] == 1000
    assert summary["latency_ms"]["max"] == 1000
    assert summary["efficiency"]["average_tool_calls_correct"] == 2.0


def test_csv_json_matrices_failures_and_report(tmp_path: Path) -> None:
    results = [
        _result("pass", "db-2", "high_latency", "db-2", "high_latency"),
        _result("fail", "unknown", "unknown", "redis-1", "connection_failure", confidence=0.9),
    ]
    run = EvaluationRun(
        run_id="run_test",
        rag_enabled=True,
        results=results,
        planned_scenarios=2,
    )
    run_dir, summary = write_run_outputs(run, tmp_path)

    with (run_dir / "results.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["expected_component"] == "db-2"
    assert rows[0]["full_diagnosis_correct"] == "True"
    assert json.loads(rows[0]["tools_used"]) == ["get_component_metrics"]
    assert json.loads((run_dir / "summary.json").read_text())["full_diagnosis_accuracy"] == 0.5
    assert (
        json.loads((run_dir / "component_confusion_matrix.json").read_text())["unknown"]["redis-1"]
        == 1
    )
    assert (
        json.loads((run_dir / "failure_type_confusion_matrix.json").read_text())["unknown"][
            "connection_failure"
        ]
        == 1
    )
    failure = json.loads((run_dir / "failures.json").read_text())[0]
    assert failure["failure_category"] == "False positive on healthy system"
    assert "telemetry_evidence_used" in failure
    assert "resume_summary" in summary
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    for heading in (
        "## Component Identification Accuracy",
        "## Failure Type Accuracy",
        "## Full Diagnosis Accuracy",
        "## Component Confusion Matrix",
        "## Failure Confusion Matrix",
        "## High-Confidence Failures",
        "## Failed Scenario Analysis",
    ):
        assert heading in report


def test_rag_comparison_uses_new_measured_metrics() -> None:
    off = aggregate_results(
        "off", False, [_result("off", "unknown", "unknown", "db-2", "high_latency")]
    )
    on = aggregate_results("on", True, [_result("on", "unknown", "unknown", "unknown", "unknown")])
    comparison = build_rag_comparison(off, on)
    assert comparison["metrics"]["full_diagnosis_accuracy"] == {
        "rag_off": 0.0,
        "rag_on": 1.0,
    }
    assert "Full diagnosis accuracy" in render_markdown_report(on, [], comparison=comparison)


def test_cleanup_failure_marks_contamination_and_stops_run() -> None:
    target = FakeTarget(_diagnosis(), fail_cleanup=True)
    run = EvaluationRunner(
        target,
        rag_enabled=False,
        isolation_wait_seconds=0,
        telemetry_wait_seconds=0,
        recovery_wait_seconds=0,
        sleeper=lambda _: None,
        progress=lambda _: None,
    ).run([_scenario(), _scenario()])
    assert run.contaminated is True
    assert run.aborted is True
    assert len(run.results) == 1
    assert run.results[0].contaminated is True


def test_rag_mode_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVAL_RAG_ENABLED", "false")
    assert EvaluationSettings(_env_file=None).rag_enabled is False


def test_log_and_metric_time_window_filtering() -> None:
    cutoff = datetime.now(UTC) - timedelta(seconds=10)
    recent_log_store.append(
        {"timestamp": (cutoff - timedelta(seconds=1)).isoformat(), "message": "old_event"}
    )
    recent_log_store.append(
        {"timestamp": (cutoff + timedelta(seconds=1)).isoformat(), "message": "new_event"}
    )
    result = get_recent_logs(RecentLogsArguments(limit=10), since=cutoff)
    assert [event["message"] for event in result["events"]] == ["new_event"]
    window_seconds = int(
        _window_from_start(datetime.now(UTC) - timedelta(seconds=12.1)).removesuffix("s")
    )
    assert window_seconds == 13
    assert _window_from_start(None) == "5m"
