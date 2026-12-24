import json
from pathlib import Path

import httpx
import pytest

from ui.services.backend import BackendClient, MalformedBackendResponseError
from ui.services.evaluation import EvaluationDataError, EvaluationRepository


def _investigation_payload() -> dict:
    return {
        "summary": "Database timing is elevated.",
        "root_cause": "slow_database",
        "confidence": 0.8,
        "affected_component": "db-2",
        "affected_component_type": "database",
        "failure_type": "high_latency",
        "impacted_components": ["api-1", "api-2"],
        "evidence": [
            {
                "source": "metrics",
                "component_id": "db-2",
                "finding": "DB latency increased.",
            }
        ],
        "recommended_actions": ["Inspect expensive queries."],
        "tools_used": ["get_recent_metrics"],
        "runbook_references": [
            {"title": "Slow Database Runbook", "source": "knowledge/runbooks/slow_database.md"}
        ],
        "investigation_stats": {
            "investigation_id": "00000000-0000-4000-8000-000000000001",
            "duration_ms": 1000,
            "tool_call_count": 1,
            "tool_calls_by_name": {"get_recent_metrics": 1},
            "input_tokens": 100,
            "output_tokens": 20,
        },
    }


def test_backend_client_health_and_deployment_calls() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/health":
            return httpx.Response(
                503,
                json={"status": "unhealthy", "database": "healthy", "redis": "unhealthy"},
            )
        return httpx.Response(
            200,
            json={
                "app_version": "1.0.0",
                "deployment_id": "test-v1",
                "git_commit": "abc",
                "environment": "local",
            },
        )

    client = BackendClient("http://api.test", 10, transport=httpx.MockTransport(handler))
    try:
        assert client.health().redis == "unhealthy"
        assert client.deployment().deployment_id == "test-v1"
    finally:
        client.close()
    assert [request.url.path for request in requests] == ["/health", "/deployment"]


def test_incident_controls_and_real_traffic_requests() -> None:
    requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.url.path == "/internal/incidents":
            return httpx.Response(
                200,
                json=[
                    {
                        "component_id": "db-2",
                        "failure_type": None,
                        "enabled": False,
                        "enabled_at": None,
                    }
                ],
            )
        if request.url.path == "/internal/incidents/enable":
            return httpx.Response(
                200,
                json={
                    "component_id": "db-2",
                    "failure_type": "high_latency",
                    "enabled": True,
                    "enabled_at": None,
                },
            )
        if request.url.path == "/internal/traffic":
            return httpx.Response(
                200,
                json={
                    "traffic_type": "orders",
                    "requested": 3,
                    "completed": 3,
                    "failed": 0,
                    "status_codes": {"200": 3},
                    "api_instances": {"api-1": 2, "api-2": 1},
                    "duration_ms": 10,
                },
            )
        return httpx.Response(404)

    client = BackendClient("http://api.test", 10, transport=httpx.MockTransport(handler))
    try:
        assert client.incidents()[0].component_id == "db-2"
        assert client.enable_component_failure("db-2", "high_latency").enabled is True
        assert client.generate_traffic("orders", 3, 2).completed == 3
    finally:
        client.close()

    assert ("POST", "/internal/incidents/enable") in requests
    assert ("POST", "/internal/traffic") in requests


def test_investigation_request_sends_only_alert() -> None:
    captured: dict = {}
    timeout: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        timeout.update(request.extensions["timeout"])
        return httpx.Response(200, json=_investigation_payload())

    client = BackendClient(
        "http://api.test",
        10,
        investigation_timeout_seconds=45,
        transport=httpx.MockTransport(handler),
    )
    try:
        result = client.investigate("Orders latency is elevated. Investigate the issue.")
    finally:
        client.close()

    assert captured == {"incident": "Orders latency is elevated. Investigate the issue."}
    assert timeout["read"] == 45
    assert result.root_cause == "slow_database"
    assert result.tools_used == ["get_recent_metrics"]


def test_malformed_backend_response_is_handled() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"unexpected": True}))
    client = BackendClient("http://api.test", 10, transport=transport)
    try:
        with pytest.raises(MalformedBackendResponseError):
            client.health()
    finally:
        client.close()


def _topology_payload() -> dict:
    return {
        "nodes": [
            {
                "component_id": "api-1",
                "component_type": "api",
                "display_name": "API-1",
                "status": "healthy",
                "metadata": {"instance_id": "api-1"},
            },
            {
                "component_id": "redis-1",
                "component_type": "cache",
                "display_name": "Redis-1",
                "status": "healthy",
                "metadata": {"role": "shared_cache"},
            },
        ],
        "edges": [{"source": "api-1", "target": "redis-1", "relationship": "uses_cache"}],
    }


def test_topology_and_component_client_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/topology":
            return httpx.Response(200, json=_topology_payload())
        return httpx.Response(
            200,
            json={
                **_topology_payload()["nodes"][0],
                "upstream_components": [],
                "downstream_components": ["redis-1"],
                "metrics": {"metrics_available": True, "average_latency_ms": 12.5},
            },
        )

    client = BackendClient("http://api.test", 10, transport=httpx.MockTransport(handler))
    try:
        topology = client.get_topology()
        component = client.get_component("api-1")
    finally:
        client.close()

    assert topology.edges[0].relationship == "uses_cache"
    assert component.metrics["average_latency_ms"] == 12.5
    assert component.downstream_components == ["redis-1"]


def test_malformed_topology_response_is_handled() -> None:
    payload = _topology_payload()
    payload["edges"][0]["target"] = "db-3"
    client = BackendClient(
        "http://api.test",
        10,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    )
    try:
        with pytest.raises(MalformedBackendResponseError):
            client.get_topology()
    finally:
        client.close()


def _write_evaluation_run(root: Path, name: str = "run_test_rag_on") -> None:
    run = root / name
    run.mkdir(parents=True)
    (run / "summary.json").write_text(
        json.dumps(
            {
                "run_id": "run_test",
                "rag_enabled": True,
                "total_scenarios": 1,
                "component_accuracy": 1.0,
                "failure_type_accuracy": 1.0,
                "full_diagnosis_accuracy": 1.0,
            }
        ),
        encoding="utf-8",
    )
    (run / "results.csv").write_text(
        "scenario_id,input_tokens,output_tokens\nhealthy_001,100,20\n",
        encoding="utf-8",
    )
    (run / "failures.json").write_text("[]", encoding="utf-8")
    (run / "component_confusion_matrix.json").write_text(
        json.dumps({"unknown": {"unknown": 1}}), encoding="utf-8"
    )
    (run / "failure_type_confusion_matrix.json").write_text(
        json.dumps({"unknown": {"unknown": 1}}), encoding="utf-8"
    )


def test_evaluation_results_load_and_missing_results_are_safe(tmp_path: Path) -> None:
    missing = EvaluationRepository(tmp_path / "missing").catalog()
    assert missing.runs == []
    assert missing.warnings

    _write_evaluation_run(tmp_path)
    repository = EvaluationRepository(tmp_path)
    catalog = repository.catalog()
    run = repository.load_run(catalog.runs[0].directory_name)

    assert run.info.summary["full_diagnosis_accuracy"] == 1.0
    assert run.results[0]["input_tokens"] == "100"
    assert run.failures == []


def test_malformed_evaluation_output_is_skipped(tmp_path: Path) -> None:
    run = tmp_path / "run_broken"
    run.mkdir()
    (run / "summary.json").write_text("not json", encoding="utf-8")
    repository = EvaluationRepository(tmp_path)

    catalog = repository.catalog()

    assert catalog.runs == []
    assert catalog.warnings == ["Skipped malformed evaluation run: run_broken"]
    with pytest.raises(EvaluationDataError):
        repository.load_run("run_broken")


def test_rag_comparison_loading(tmp_path: Path) -> None:
    comparison_dir = tmp_path / "comparison_latest"
    comparison_dir.mkdir()
    payload = {"metrics": {"root_cause_accuracy": {"rag_off": 0.5, "rag_on": 0.75}}}
    (comparison_dir / "rag_comparison.json").write_text(json.dumps(payload), encoding="utf-8")

    assert EvaluationRepository(tmp_path).latest_comparison() == payload
