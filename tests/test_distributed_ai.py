import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.ai.client import LLMResponse
from app.ai.investigator import Investigator
from app.ai.schemas import InvestigationRequest, InvestigationResponse
from app.ai.tools import components
from app.ai.tools.base import EmptyToolArguments
from app.ai.tools.components import (
    CompareComponentsArguments,
    ComponentArguments,
    ComponentMetricsArguments,
    compare_components,
    get_component_health,
    get_component_metrics,
)
from app.ai.tools.logs import RecentLogsArguments, get_recent_logs
from app.ai.tools.registry import build_tool_registry
from app.ai.tools.topology import get_topology
from app.ai.tools.trace import RequestTraceArguments, get_request_trace
from app.observability.logging import log_event, recent_log_store
from tests.test_ai import FakeLLMClient, tool_response


def _raw_metrics(component, _window="5m") -> dict:
    common = {"metrics_available": True}
    if component.component_type == "api":
        return {
            **common,
            "request_rate_per_second": 2,
            "average_latency_ms": 25,
            "error_rate": 0,
            "cpu_percent": 10,
            "memory_mb": 100,
        }
    if component.component_type == "database":
        return {
            **common,
            "query_rate_per_second": 3,
            "average_query_latency_ms": 40 if component.component_id != "db-2" else 900,
            "query_errors_last_5m": 0,
        }
    if component.component_type == "cache":
        return {
            **common,
            "operation_rate_per_second": 4,
            "average_operation_latency_ms": 5,
            "errors_last_5m": 0,
            "cache_hits_last_5m": 20,
            "cache_misses_last_5m": 1,
        }
    return {
        **common,
        "request_rate_per_second": 2,
        "average_upstream_latency_ms": 25,
        "backend_error_rate": 0,
        "backend_errors_last_5m": 0,
    }


def test_topology_tool_returns_graph_without_incident_state() -> None:
    result = get_topology(EmptyToolArguments())
    serialized = json.dumps(result)

    assert len(result["nodes"]) == 7
    assert len(result["edges"]) == 10
    assert "failure_type" not in serialized
    assert "enabled_at" not in serialized
    assert "/internal/incidents" not in serialized


def test_component_health_uses_observations_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(components, "summarized_metrics", _raw_metrics)
    monkeypatch.setattr(
        components,
        "check_component_health",
        lambda _: SimpleNamespace(
            components={
                "api-1": "healthy",
                "api-2": "healthy",
                "redis-1": "healthy",
                "db-1": "healthy",
                "db-2": "healthy",
                "db-3": "healthy",
            }
        ),
    )

    result = get_component_health(ComponentArguments(component_id="db-2"))

    assert result == {
        "component_id": "db-2",
        "component_type": "database",
        "status": "degraded",
        "recent_availability": "healthy",
        "error_summary": {"metrics_available": True, "error_count": 0},
    }
    assert "failure_type" not in result


def test_component_metrics_are_compact_and_type_specific(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(components, "summarized_metrics", _raw_metrics)

    result = get_component_metrics(
        ComponentMetricsArguments(component_id="redis-1", time_window="15m")
    )

    assert result["time_window"] == "15m"
    assert result["metrics"] == {
        "metrics_available": True,
        "request_rate_per_second": 4,
        "latency_ms": 5,
        "error_count": 0,
        "cache_hits": 20,
        "cache_misses": 1,
    }


def test_comparative_metrics_distinguish_database_peer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(components, "summarized_metrics", _raw_metrics)

    result = compare_components(
        CompareComponentsArguments(
            component_ids=["db-1", "db-2", "db-3"],
            metrics=["latency_ms", "error_count"],
        )
    )

    assert result["peer_types_match"] is True
    values = {item["component_id"]: item["metrics"]["latency_ms"] for item in result["components"]}
    assert values == {"db-1": 40, "db-2": 900, "db-3": 40}


def test_recent_logs_support_component_and_time_filters() -> None:
    log_event(
        logging.INFO,
        "db_query_completed",
        database_node="db-2",
        query_duration_ms=800,
        request_id="trace-1",
    )
    log_event(
        logging.INFO,
        "db_query_completed",
        database_node="db-3",
        query_duration_ms=10,
        request_id="trace-2",
    )

    result = get_recent_logs(RecentLogsArguments(component_id="db-2", time_window="1m", limit=10))

    assert result["returned"] == 1
    assert result["events"][0]["database_node"] == "db-2"


def test_request_trace_correlates_api_database_and_redis_events() -> None:
    timestamp = datetime.now(UTC).isoformat()
    recent_log_store.append(
        {
            "timestamp": timestamp,
            "log_level": "INFO",
            "message": "db_query_completed",
            "component_id": "api-1",
            "database_node": "db-2",
            "query_duration_ms": 900,
            "request_id": "trace-123",
        }
    )
    recent_log_store.append(
        {
            "timestamp": timestamp,
            "log_level": "INFO",
            "message": "redis_operation_completed",
            "component_id": "api-1",
            "redis_node": "redis-1",
            "duration_ms": 4,
            "request_id": "trace-123",
        }
    )
    recent_log_store.append(
        {
            "timestamp": timestamp,
            "log_level": "INFO",
            "message": "request_completed",
            "component_id": "api-1",
            "endpoint": "/orders",
            "duration_ms": 920,
            "status_code": 200,
            "request_id": "trace-123",
        }
    )

    result = get_request_trace(RequestTraceArguments(request_id="trace-123"))

    assert result["complete"] is True
    assert {item["component_id"] for item in result["path"]} == {
        "api-1",
        "db-2",
        "redis-1",
    }


@pytest.mark.parametrize(
    "field,value",
    [("affected_component", "postgresql"), ("failure_type", "packet_loss")],
)
def test_diagnosis_rejects_unapproved_component_and_failure(field: str, value: str) -> None:
    payload = _diagnosis_payload("unknown", "unknown", "unknown")
    payload[field] = value

    with pytest.raises(ValidationError):
        InvestigationResponse.model_validate(payload)


def test_unknown_diagnosis_is_valid() -> None:
    diagnosis = InvestigationResponse.model_validate(
        _diagnosis_payload("unknown", "unknown", "unknown")
    )

    assert diagnosis.affected_component == "unknown"
    assert diagnosis.failure_type.value == "unknown"
    assert diagnosis.root_cause.value == "unknown"


def _diagnosis_payload(component: str, component_type: str, failure_type: str) -> dict:
    impacted = ["api-1", "api-2"] if component in {"db-2", "redis-1"} else []
    return {
        "summary": "Mocked distributed diagnosis.",
        "affected_component": component,
        "affected_component_type": component_type,
        "failure_type": failure_type,
        "confidence": 0.85 if component != "unknown" else 0.2,
        "impacted_components": impacted,
        "evidence": [
            {
                "source": "metrics",
                "component_id": component,
                "finding": "Mocked component telemetry supports this conclusion.",
            }
        ],
        "recommended_actions": ["Inspect the affected component safely."],
        "tools_used": [],
        "runbook_references": [],
    }


@pytest.mark.parametrize(
    ("component", "component_type", "failure_type", "legacy"),
    [
        ("db-2", "database", "high_latency", "slow_database"),
        ("redis-1", "cache", "connection_failure", "redis_failure"),
        ("api-1", "api", "cpu_saturation", "cpu_saturation"),
        ("unknown", "unknown", "unknown", "unknown"),
    ],
)
def test_mocked_distributed_diagnoses(
    monkeypatch: pytest.MonkeyPatch,
    component: str,
    component_type: str,
    failure_type: str,
    legacy: str,
) -> None:
    monkeypatch.setattr(components, "summarized_metrics", _raw_metrics)
    payload = _diagnosis_payload(component, component_type, failure_type)
    content = json.dumps(payload)
    fake_client = FakeLLMClient(
        [
            tool_response(
                "get_component_metrics",
                '{"component_id":"db-2","time_window":"5m"}',
            ),
            LLMResponse(
                content=content,
                tool_calls=(),
                assistant_message={"role": "assistant", "content": content},
            ),
        ]
    )

    result = Investigator(
        fake_client,
        tool_registry=build_tool_registry(rag_enabled=False),
        max_rounds=3,
    ).investigate(InvestigationRequest(incident="Investigate distributed latency."))

    assert result.affected_component == component
    assert result.failure_type.value == failure_type
    assert result.root_cause.value == legacy
    assert result.tools_used == ["get_component_metrics"]
