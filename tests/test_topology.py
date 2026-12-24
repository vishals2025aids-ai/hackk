from types import SimpleNamespace

import pytest

from app.incidents.manager import incident_manager
from app.incidents.models import FailureType
from app.topology import service

EXPECTED_COMPONENTS = {
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
}
EXPECTED_EDGES = {
    ("load-balancer", "api-1", "routes_to"),
    ("load-balancer", "api-2", "routes_to"),
    ("api-1", "redis-1", "uses_cache"),
    ("api-2", "redis-1", "uses_cache"),
    ("api-1", "db-1", "writes_to"),
    ("api-1", "db-2", "reads_from"),
    ("api-1", "db-3", "reads_from"),
    ("api-2", "db-1", "writes_to"),
    ("api-2", "db-2", "reads_from"),
    ("api-2", "db-3", "reads_from"),
}


@pytest.fixture(autouse=True)
def stable_topology(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "_load_balancer_health", lambda: "healthy")
    monkeypatch.setattr(
        service,
        "check_component_health",
        lambda _: SimpleNamespace(
            components={component_id: "healthy" for component_id in EXPECTED_COMPONENTS}
        ),
    )
    monkeypatch.setattr(
        service,
        "summarized_metrics",
        lambda _: {"metrics_available": True, "error_rate": 0.0},
    )


def test_topology_returns_all_nodes_and_valid_edges(client) -> None:
    response = client.get("/topology")

    assert response.status_code == 200
    payload = response.json()
    assert {node["component_id"] for node in payload["nodes"]} == EXPECTED_COMPONENTS
    assert {
        (edge["source"], edge["target"], edge["relationship"]) for edge in payload["edges"]
    } == EXPECTED_EDGES
    assert {node["status"] for node in payload["nodes"]} <= {
        "healthy",
        "degraded",
        "unhealthy",
    }
    assert "incident" not in response.text.lower()
    assert "failure" not in response.text.lower()


def test_component_lookup_returns_connections_metrics_and_metadata(client) -> None:
    response = client.get("/components/db-2")

    assert response.status_code == 200
    payload = response.json()
    assert payload["component_type"] == "database"
    assert payload["metadata"]["role"] == "read"
    assert payload["upstream_components"] == ["api-1", "api-2"]
    assert payload["downstream_components"] == []
    assert payload["metrics"]["metrics_available"] is True


def test_missing_component_returns_404(client) -> None:
    response = client.get("/components/not-a-component")

    assert response.status_code == 404
    assert response.json()["detail"] == "Unknown component: not-a-component"


def test_reachable_component_with_elevated_latency_is_degraded(
    client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def elevated_api(component):
        if component.component_id == "api-1":
            return {
                "metrics_available": True,
                "average_latency_ms": 1000,
                "error_rate": 0,
                "cpu_percent": 0,
            }
        return {"metrics_available": True, "error_rate": 0}

    monkeypatch.setattr(service, "summarized_metrics", elevated_api)

    response = client.get("/components/api-1")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"


def test_unreachable_component_is_unhealthy(client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        service,
        "check_component_health",
        lambda _: SimpleNamespace(
            components={
                component_id: "unhealthy" if component_id == "redis-1" else "healthy"
                for component_id in EXPECTED_COMPONENTS
            }
        ),
    )

    response = client.get("/components/redis-1")

    assert response.status_code == 200
    assert response.json()["status"] == "unhealthy"


def test_active_component_failure_changes_only_target_status(client) -> None:
    incident_manager.enable("db-2", FailureType.HIGH_LATENCY)

    response = client.get("/topology")

    statuses = {node["component_id"]: node["status"] for node in response.json()["nodes"]}
    assert statuses["db-2"] == "degraded"
    assert statuses["db-3"] == "healthy"
