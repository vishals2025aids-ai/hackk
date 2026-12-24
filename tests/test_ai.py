import json
import logging
from typing import Any

from fastapi.testclient import TestClient

from app.ai.client import LLMResponse, LLMToolCall
from app.ai.investigator import Investigator
from app.ai.routes import get_investigator
from app.ai.tools.base import (
    EmptyToolArguments,
    ToolExecutionError,
    ToolRegistry,
    ToolSpec,
)
from app.ai.tools.registry import build_tool_registry
from app.core.config import settings
from app.incidents.manager import incident_manager
from app.incidents.models import IncidentType
from app.observability.logging import log_event


class FakeLLMClient:
    model_name = "mock-tool-model"

    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = []

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        self.calls.append((list(messages), list(tools)))
        return self.responses.pop(0)


def tool_response(name: str, arguments: str = "{}") -> LLMResponse:
    tool_call = LLMToolCall(
        id="call-1",
        name=name,
        arguments_json=arguments,
    )
    return LLMResponse(
        content=None,
        tool_calls=(tool_call,),
        assistant_message={
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            ],
        },
        input_tokens=20,
        output_tokens=5,
    )


def final_response(*, confidence: float = 0.74) -> LLMResponse:
    content = json.dumps(
        {
            "summary": "Recent evidence suggests a deployment-related cause is unlikely.",
            "root_cause": "unknown",
            "confidence": confidence,
            "affected_component": "unknown",
            "affected_component_type": "unknown",
            "failure_type": "unknown",
            "impacted_components": [],
            "evidence": [
                {
                    "source": "deployment",
                    "component_id": "unknown",
                    "finding": "Deployment metadata alone does not identify the failure.",
                }
            ],
            "recommended_actions": ["Collect additional metrics and logs."],
            "tools_used": [],
        }
    )
    return LLMResponse(
        content=content,
        tool_calls=(),
        assistant_message={"role": "assistant", "content": content},
        input_tokens=30,
        output_tokens=40,
    )


def override_investigator(client: TestClient, investigator: Investigator) -> None:
    client.app.dependency_overrides[get_investigator] = lambda: investigator


def test_valid_investigation_uses_tool_and_returns_schema(client: TestClient) -> None:
    fake_client = FakeLLMClient([tool_response("get_recent_metrics"), final_response()])
    override_investigator(client, Investigator(fake_client, max_rounds=3))

    response = client.post(
        "/ai/investigate",
        json={"incident": "Orders API latency is unusually high. Investigate it."},
    )

    assert response.status_code == 200
    assert response.json()["root_cause"] == "unknown"
    assert response.json()["confidence"] == 0.74
    assert response.json()["failure_type"] == "unknown"
    assert response.json()["affected_component_type"] == "unknown"
    assert response.json()["tools_used"] == ["get_recent_metrics"]
    assert response.json()["investigation_stats"]["tool_call_count"] == 1
    assert response.json()["investigation_stats"]["input_tokens"] == 50
    assert response.json()["investigation_stats"]["output_tokens"] == 45
    assert len(fake_client.calls) == 2
    second_round_messages = fake_client.calls[1][0]
    assert second_round_messages[-1]["role"] == "tool"
    assert second_round_messages[-1]["role"] == "tool"


def test_malformed_investigation_request_returns_422(client: TestClient) -> None:
    fake_client = FakeLLMClient([])
    override_investigator(client, Investigator(fake_client))

    response = client.post("/ai/investigate", json={"incident": "short"})

    assert response.status_code == 422
    assert fake_client.calls == []


def test_missing_baseten_configuration_returns_503(
    client: TestClient,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "llm_provider", "baseten")
    monkeypatch.setattr(settings, "baseten_api_key", None)
    monkeypatch.setattr(settings, "baseten_model", "")

    response = client.post(
        "/ai/investigate",
        json={"incident": "Investigate abnormal API response latency."},
    )

    assert response.status_code == 503
    assert "BASETEN_API_KEY" in response.json()["detail"]
    assert "BASETEN_MODEL" in response.json()["detail"]


def test_tool_registry_executes_validated_read_only_tool() -> None:
    registry = build_tool_registry()

    result = registry.execute("get_deployment_info", {"component_id": "api-1"})

    assert result == {
        "component_id": "api-1",
        "component_type": "api",
        "app_version": settings.app_version,
        "deployment_id": settings.deployment_id,
        "git_commit": settings.git_commit,
        "environment": settings.environment,
        "metadata": {"instance_id": "api-1"},
        "instance_id": "api-1",
    }


def test_maximum_investigation_rounds_returns_502(client: TestClient) -> None:
    fake_client = FakeLLMClient([tool_response("get_deployment_info")])
    override_investigator(client, Investigator(fake_client, max_rounds=1))

    response = client.post(
        "/ai/investigate",
        json={"incident": "Investigate abnormal API response latency."},
    )

    assert response.status_code == 502
    assert "bounded" in response.json()["detail"]


def test_invalid_tool_request_returns_502(client: TestClient) -> None:
    fake_client = FakeLLMClient([tool_response("read_arbitrary_file")])
    override_investigator(client, Investigator(fake_client, max_rounds=3))

    response = client.post(
        "/ai/investigate",
        json={"incident": "Investigate abnormal API response latency."},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Unknown investigation tool: read_arbitrary_file"


def test_invalid_diagnosis_schema_returns_502(client: TestClient) -> None:
    fake_client = FakeLLMClient(
        [tool_response("get_recent_metrics"), final_response(confidence=1.5)]
    )
    override_investigator(client, Investigator(fake_client, max_rounds=2))

    response = client.post(
        "/ai/investigate",
        json={"incident": "Investigate abnormal API response latency."},
    )

    assert response.status_code == 502
    assert "required schema" in response.json()["detail"]


def test_invalid_diagnosis_can_be_corrected_within_round_limit(
    client: TestClient,
) -> None:
    fake_client = FakeLLMClient(
        [
            tool_response("get_recent_metrics"),
            final_response(confidence=1.5),
            final_response(confidence=0.4),
        ]
    )
    override_investigator(client, Investigator(fake_client, max_rounds=3))

    response = client.post(
        "/ai/investigate",
        json={"incident": "Investigate abnormal API response latency."},
    )

    assert response.status_code == 200
    assert response.json()["confidence"] == 0.4
    correction_messages = fake_client.calls[2][0]
    assert "did not match the required diagnosis schema" in correction_messages[-1]["content"]


def test_tool_execution_failure_is_returned_to_model_safely(client: TestClient) -> None:
    def unavailable_tool(_: Any) -> dict[str, Any]:
        raise ToolExecutionError("provider details must not leak")

    registry = ToolRegistry(
        [
            ToolSpec(
                name="get_recent_metrics",
                description="Test tool",
                arguments_model=EmptyToolArguments,
                handler=unavailable_tool,
            )
        ]
    )
    fake_client = FakeLLMClient([tool_response("get_recent_metrics"), final_response()])
    override_investigator(
        client,
        Investigator(fake_client, tool_registry=registry, max_rounds=3),
    )

    response = client.post(
        "/ai/investigate",
        json={"incident": "Investigate abnormal API response latency."},
    )

    assert response.status_code == 200
    assert response.json()["tools_used"] == ["get_recent_metrics"]
    tool_result = json.loads(fake_client.calls[1][0][-1]["content"])
    assert tool_result == {
        "error": "tool_temporarily_unavailable",
        "error_type": "ToolExecutionError",
    }
    assert "provider details" not in fake_client.calls[1][0][-1]["content"]


def test_ai_logs_tool_hides_incident_control_state() -> None:
    incident_manager.enable(IncidentType.SLOW_DATABASE)
    log_event(
        logging.INFO,
        "request_completed",
        method="POST",
        path="/internal/incidents/slow_database/enable",
        endpoint="/internal/incidents/{incident_type}/enable",
        status_code=200,
    )
    log_event(
        logging.WARNING,
        "api_cpu_workload",
        component_id="api-1",
        iterations=100_000,
    )
    log_event(
        logging.WARNING,
        "database_query_slow",
        database_node="db-2",
        duration_ms=2_000,
    )
    log_event(
        logging.ERROR,
        "redis_operation_failed",
        redis_operation="get",
        exception_type="ConnectionError",
        error_message="Redis connection unavailable",
    )

    registry = build_tool_registry()
    result = registry.execute("get_recent_logs", {"limit": 50})
    serialized_result = json.dumps(result)

    assert "incident_enabled" not in serialized_result
    assert "incident_injected" not in serialized_result
    assert "incident_type" not in serialized_result
    assert "failure_type" not in serialized_result
    assert "api_cpu_workload" not in serialized_result
    assert "database_query_slow" not in serialized_result
    assert "/internal" not in serialized_result
    assert "redis_operation_failed" in serialized_result
    assert {definition["function"]["name"] for definition in registry.definitions} == {
        "get_topology",
        "get_component_health",
        "get_component_metrics",
        "compare_components",
        "get_service_health",
        "get_recent_metrics",
        "get_recent_logs",
        "get_request_trace",
        "get_deployment_info",
        "search_runbooks",
    }
