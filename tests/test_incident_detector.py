import asyncio
from unittest.mock import MagicMock

from app.ai.schemas import HumanApprovalPackage, InvestigationResponse
from app.incidents.detector import IncidentDetector


def _healthy_snapshot():
    return {
        "nodes": [
            {"id": "api-1", "status": "healthy", "latency_ms": 10.0, "error_rate": 0.0, "cpu_percent": 5.0},
            {"id": "db-2", "status": "healthy", "latency_ms": 12.0, "error_rate": 0.0, "cpu_percent": 5.0},
        ]
    }


def _degraded_snapshot():
    return {
        "nodes": [
            {"id": "api-1", "status": "healthy", "latency_ms": 10.0, "error_rate": 0.0, "cpu_percent": 5.0},
            {"id": "db-2", "status": "degraded", "latency_ms": 1400.0, "error_rate": 0.0, "cpu_percent": 15.0},
        ]
    }


def test_anomaly_detection_and_duplicate_prevention() -> None:
    snapshots = [_healthy_snapshot(), _degraded_snapshot(), _degraded_snapshot()]
    idx = 0

    def snap():
        nonlocal idx
        val = snapshots[min(idx, len(snapshots) - 1)]
        idx += 1
        return val

    detector = IncidentDetector(snapshot_fn=snap, redis_client=_FakeRedis(), auto_investigate=False)
    assert detector.evaluate_once() == []
    created = detector.evaluate_once()
    assert len(created) == 1
    assert created[0].component_id == "db-2"
    assert created[0].failure_type == "high_latency"
    assert created[0].severity == "warning"
    assert created[0].approval_status == "pending"

    # Ongoing anomaly should not create a duplicate incident
    assert detector.evaluate_once() == []
    assert len(detector.list_incidents()) == 1


def test_auto_investigation_trigger_retry_and_approval_enforcement() -> None:
    snapshots = [_healthy_snapshot(), _degraded_snapshot()]
    idx = 0

    def snap():
        nonlocal idx
        val = snapshots[min(idx, len(snapshots) - 1)]
        idx += 1
        return val

    diagnosis = InvestigationResponse(
        summary="DB-2 is slow",
        affected_component="db-2",
        affected_component_type="database",
        failure_type="high_latency",
        confidence=0.85,
        impacted_components=["api-1"],
        evidence=[],
        recommended_actions=["Check DB-2 I/O"],
        tools_used=["get_component_metrics"],
        approval_package=HumanApprovalPackage(
            incident_id="inc-1",
            root_cause="slow_database",
            failure_type="high_latency",
            affected_component="db-2",
            confidence=0.85,
            evidence=[],
            impacted_components=["api-1"],
            recommended_actions=["Check DB-2 I/O"],
            risks=["Brief interruption"],
            potential_impact="Affects api-1",
            validation_steps=["Check latency"],
            rollback_plan=["Revert change"],
        ),
    )
    mock_inv = MagicMock()
    mock_inv.investigate.side_effect = [RuntimeError("transient"), diagnosis]

    detector = IncidentDetector(
        snapshot_fn=snap,
        investigator_factory=lambda: mock_inv,
        redis_client=_FakeRedis(),
        auto_investigate=True,
        cooldown_seconds=60.0,
    )
    detector.evaluate_once()
    created = detector.evaluate_once()
    assert len(created) == 1
    assert created[0].investigation_status == "completed"
    assert created[0].root_cause == "slow_database"
    assert created[0].approval_status == "pending"
    assert mock_inv.investigate.call_count == 2


def test_monitoring_loop_handles_errors_gracefully() -> None:
    def failing_snap():
        raise RuntimeError("prometheus down")

    detector = IncidentDetector(snapshot_fn=failing_snap, auto_investigate=False)

    async def _run():
        task = asyncio.create_task(detector.run_loop(0.01))
        await asyncio.sleep(0.03)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: dict[str, list[str]] = {}

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> bool:
        if nx and key in self.kv:
            return False
        self.kv[key] = value
        return True

    def hset(self, name: str, key: str, value: str) -> int:
        self.hashes.setdefault(name, {})[key] = value
        return 1

    def hmget(self, name: str, keys: list[str]) -> list[str | None]:
        h = self.hashes.get(name, {})
        return [h.get(k) for k in keys]

    def lpush(self, name: str, value: str) -> int:
        self.lists.setdefault(name, []).insert(0, value)
        return len(self.lists[name])

    def ltrim(self, name: str, start: int, end: int) -> bool:
        self.lists[name] = self.lists.get(name, [])[start : end + 1]
        return True

    def lrange(self, name: str, start: int, end: int) -> list[str]:
        return self.lists.get(name, [])[start : end + 1]

    def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if key in self.kv:
                del self.kv[key]
                removed += 1
        return removed


def test_redis_persistence_and_cross_instance_deduplication() -> None:
    shared_redis = _FakeRedis()
    seq_a = [_healthy_snapshot(), _degraded_snapshot()]
    seq_b = [_healthy_snapshot(), _degraded_snapshot()]
    idx_a, idx_b = 0, 0

    def snap_a():
        nonlocal idx_a
        v = seq_a[min(idx_a, len(seq_a) - 1)]
        idx_a += 1
        return v

    def snap_b():
        nonlocal idx_b
        v = seq_b[min(idx_b, len(seq_b) - 1)]
        idx_b += 1
        return v

    api_1 = IncidentDetector(snapshot_fn=snap_a, redis_client=shared_redis, auto_investigate=False)
    api_2 = IncidentDetector(snapshot_fn=snap_b, redis_client=shared_redis, auto_investigate=False)

    api_1.evaluate_once()
    api_2.evaluate_once()

    created_1 = api_1.evaluate_once()
    created_2 = api_2.evaluate_once()

    assert len(created_1) == 1
    assert len(created_2) == 0  # Deduplicated across instances via Redis NX lock
    assert len(api_2.list_incidents()) == 1
    assert api_2.list_incidents()[0].incident_id == created_1[0].incident_id


def test_resolve_incident_allows_redetection_and_per_component_cooldown() -> None:
    shared_redis = _FakeRedis()
    detector = IncidentDetector(
        snapshot_fn=_degraded_snapshot,
        redis_client=shared_redis,
        auto_investigate=False,
    )
    detector._previous_status = {"api-1": "healthy", "db-2": "healthy"}
    first = detector.evaluate_once()
    assert len(first) == 1
    assert detector.evaluate_once() == []

    resolved = detector.resolve_incident(first[0].incident_id)
    assert resolved is not None
    assert resolved.resolution_status == "resolved"

    # Once resolved, a new healthy -> degraded transition can be detected again
    detector._previous_status["db-2"] = "healthy"
    second = detector.evaluate_once()
    assert len(second) == 1
    assert second[0].incident_id != first[0].incident_id


def test_detector_reads_topology_node_component_id_field() -> None:
    shared_redis = _FakeRedis()
    snapshots = [
        {"nodes": [{"component_id": "db-2", "status": "healthy"}]},
        {"nodes": [{"component_id": "db-2", "status": "degraded"}]},
    ]
    idx = 0

    def snap():
        nonlocal idx
        v = snapshots[min(idx, len(snapshots) - 1)]
        idx += 1
        return v

    detector = IncidentDetector(snapshot_fn=snap, redis_client=shared_redis, auto_investigate=False)
    assert detector.evaluate_once() == []
    created = detector.evaluate_once()
    assert len(created) == 1
    assert created[0].component_id == "db-2"
