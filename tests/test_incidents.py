from time import perf_counter

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.incidents import traffic as traffic_module
from app.incidents.manager import incident_manager
from app.incidents.models import SUPPORTED_FAILURES, TrafficRequest
from app.observability import database as database_module
from app.observability.database import instrument_database
from app.services.products import PRODUCTS_CACHE_KEY


def test_supported_failure_mapping(client: TestClient) -> None:
    response = client.get("/internal/incidents/supported")

    assert response.status_code == 200
    assert response.json() == {
        component_id: [failure.value for failure in failures]
        for component_id, failures in SUPPORTED_FAILURES.items()
    }


def test_incidents_are_disabled_by_default(client: TestClient) -> None:
    response = client.get("/internal/incidents")

    assert response.status_code == 200
    states = response.json()
    assert len(states) == 7
    assert all(state["enabled"] is False for state in states)
    assert all(state["failure_type"] is None for state in states)
    assert all(state["enabled_at"] is None for state in states)


def test_component_failure_can_be_enabled_and_cleared(client: TestClient) -> None:
    enabled = client.post(
        "/internal/incidents/enable",
        json={"component_id": "db-2", "failure_type": "high_latency"},
    )

    assert enabled.status_code == 200
    assert enabled.json()["component_id"] == "db-2"
    assert enabled.json()["failure_type"] == "high_latency"
    assert enabled.json()["enabled"] is True
    assert enabled.json()["enabled_at"] is not None
    listed = {state["component_id"]: state for state in client.get("/internal/incidents").json()}
    assert listed["db-2"]["enabled"] is True

    metrics_while_active = client.get("/metrics").text
    assert (
        'incident_active{component_id="db-2",failure_type="high_latency"} 1.0'
        in metrics_while_active
    )

    disabled = client.post("/internal/incidents/disable", json={"component_id": "db-2"})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert disabled.json()["failure_type"] is None


def test_invalid_component_failure_combination_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/internal/incidents/enable",
        json={"component_id": "db-2", "failure_type": "cpu_saturation"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "cpu_saturation is not supported for db-2"


def test_db_2_high_latency_affects_only_db_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "database_failure_delay_seconds", 0.06)
    sleep_calls: list[float] = []
    monkeypatch.setattr(database_module, "sleep", sleep_calls.append)
    db_2 = create_engine("sqlite+pysqlite:///:memory:")
    db_3 = create_engine("sqlite+pysqlite:///:memory:")
    instrument_database(db_2, database_node="db-2")
    instrument_database(db_3, database_node="db-3")
    incident_manager.enable("db-2", SUPPORTED_FAILURES["db-2"][0])

    with db_2.connect() as connection:
        connection.execute(text("SELECT 1"))

    with db_3.connect() as connection:
        connection.execute(text("SELECT 1"))

    assert sleep_calls == [0.06]
    db_2.dispose()
    db_3.dispose()


def test_database_connection_failure_produces_error_metric() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    instrument_database(engine, database_node="db-2")
    labels = {
        "component_id": settings.component_id,
        "database_node": "db-2",
        "operation": "SELECT",
    }
    before = REGISTRY.get_sample_value("db_query_errors_total", labels) or 0
    incident_manager.enable("db-2", SUPPORTED_FAILURES["db-2"][1])

    with pytest.raises(OperationalError):
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    after = REGISTRY.get_sample_value("db_query_errors_total", labels) or 0
    assert after >= before + 1
    engine.dispose()


def test_redis_connection_failure_falls_back_and_recovers(client: TestClient) -> None:
    assert (
        client.post(
            "/internal/incidents/enable",
            json={"component_id": "redis-1", "failure_type": "connection_failure"},
        ).status_code
        == 200
    )
    degraded_response = client.get("/products")

    assert degraded_response.status_code == 200
    assert len(degraded_response.json()) == 2
    assert client.app.state.fake_redis.operations == []

    assert (
        client.post(
            "/internal/incidents/disable",
            json={"component_id": "redis-1"},
        ).status_code
        == 200
    )
    restored_response = client.get("/products")

    assert restored_response.status_code == 200
    assert client.app.state.fake_redis.operations == [
        ("get", PRODUCTS_CACHE_KEY),
        ("setex", PRODUCTS_CACHE_KEY),
    ]


def test_api_1_cpu_failure_does_not_change_api_2_state(client: TestClient) -> None:
    response = client.post(
        "/internal/incidents/enable",
        json={"component_id": "api-1", "failure_type": "cpu_saturation"},
    )

    assert response.status_code == 200
    assert incident_manager.active_failure("api-1").value == "cpu_saturation"
    assert incident_manager.active_failure("api-2") is None


def test_load_balancer_failure_rejects_only_selected_backend_path(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "instance_id", "api-1")
    monkeypatch.setattr(settings, "component_id", "api-1")
    incident_manager.enable("load-balancer", SUPPORTED_FAILURES["load-balancer"][0])

    rejected = client.get("/orders")
    control = client.get("/internal/incidents")

    assert rejected.status_code == 503
    assert rejected.json()["detail"] == "Selected backend is temporarily unavailable"
    assert control.status_code == 200


def test_traffic_generator_uses_only_configured_load_balancer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []

    class FakeResponse:
        status_code = 200
        is_success = True
        headers = {"X-Instance-ID": "api-1"}

    class FakeClient:
        def __init__(self, *, base_url: str, timeout: float) -> None:
            calls.append((base_url, f"timeout={timeout}"))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def get(self, path: str) -> FakeResponse:
            calls.append(("path", path))
            return FakeResponse()

    monkeypatch.setattr(settings, "load_balancer_url", "http://nginx:8080")
    monkeypatch.setattr(traffic_module.httpx, "Client", FakeClient)

    result = traffic_module.generate_traffic(
        TrafficRequest(traffic_type="mixed", request_count=4, concurrency=2)
    )

    assert result.completed == 4
    assert {value for key, value in calls if key == "path"} == {"/products", "/orders"}
    assert all(key in {"http://nginx:8080", "path"} for key, _ in calls)


@pytest.mark.parametrize(
    "payload",
    [
        {"traffic_type": "orders", "request_count": 201, "concurrency": 3},
        {"traffic_type": "orders", "request_count": 20, "concurrency": 21},
        {"traffic_type": "external", "request_count": 20, "concurrency": 3},
    ],
)
def test_traffic_limits_and_types_are_enforced(client: TestClient, payload: dict) -> None:
    assert client.post("/internal/traffic", json=payload).status_code == 422


def test_legacy_evaluation_endpoints_remain_compatible(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "slow_database_delay_seconds", 0.08)
    assert client.post("/internal/incidents/slow_database/enable").status_code == 200
    started = perf_counter()
    assert client.get("/orders").status_code == 200
    assert perf_counter() - started >= 0.07
    assert client.post("/internal/incidents/slow_database/disable").status_code == 200


def test_incident_controls_are_forbidden_outside_local_environment(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "environment", "production")

    assert client.get("/internal/incidents").status_code == 403
    assert (
        client.post(
            "/internal/incidents/enable",
            json={"component_id": "db-2", "failure_type": "high_latency"},
        ).status_code
        == 403
    )
    assert client.post("/internal/traffic", json={}).status_code == 403
