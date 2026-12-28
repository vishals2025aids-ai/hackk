import asyncio
import logging
from datetime import datetime, timezone
from time import monotonic
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.ai.investigator import Investigator
from app.ai.providers.factory import build_llm_client
from app.ai.schemas import InvestigationRequest
from app.core.config import settings
from app.observability.logging import log_event
from redis import Redis
from redis.exceptions import RedisError

from app.topology.service import get_topology


class DetectedIncident(BaseModel):
    incident_id: str
    component_id: str
    failure_type: str
    severity: Literal["warning", "critical"]
    evidence: dict[str, Any] = Field(default_factory=dict)
    detected_at: str
    investigation_status: Literal["pending", "in_progress", "completed", "failed"] = "pending"
    resolution_status: Literal["open", "resolved"] = "open"
    root_cause: str | None = None
    approval_status: str = "pending"
    investigation_result: dict[str, Any] | None = None


class IncidentDetector:
    def __init__(
        self,
        *,
        snapshot_fn: Callable[[], dict[str, Any]] | None = None,
        investigator_factory: Callable[[], Investigator] | None = None,
        redis_client: Any | None = None,
        auto_investigate: bool | None = None,
        cooldown_seconds: float | None = None,
    ) -> None:
        self._redis = redis_client
        self._snapshot_fn = snapshot_fn or (
            lambda: get_topology(self._get_redis()).model_dump()
        )
        self._investigator_factory = investigator_factory or (
            lambda: Investigator(build_llm_client())
        )
        self._auto_investigate = (
            settings.auto_investigation_enabled if auto_investigate is None else auto_investigate
        )
        self._cooldown_seconds = (
            settings.auto_investigation_cooldown_seconds
            if cooldown_seconds is None
            else cooldown_seconds
        )
        self._incidents: list[DetectedIncident] = []
        self._previous_status: dict[str, str] = {}
        self._last_investigation_at: float = 0.0

    def _get_redis(self) -> Any:
        if self._redis is None:
            self._redis = Redis.from_url(settings.redis_url, decode_responses=True)
        return self._redis

    def list_incidents(self) -> list[DetectedIncident]:
        try:
            client = self._get_redis()
            ids = client.lrange("detected_incidents:order", 0, 99)
            if not ids:
                return list(self._incidents)
            raw_records = client.hmget("detected_incidents:records", ids)
            return [
                DetectedIncident.model_validate_json(raw)
                for raw in raw_records
                if raw
            ]
        except (RedisError, Exception):
            return list(self._incidents)

    def _save_incident(self, incident: DetectedIncident, *, is_new: bool = False) -> None:
        try:
            client = self._get_redis()
            client.hset(
                "detected_incidents:records",
                incident.incident_id,
                incident.model_dump_json(),
            )
            if is_new:
                client.lpush("detected_incidents:order", incident.incident_id)
                client.ltrim("detected_incidents:order", 0, 99)
        except (RedisError, Exception) as exc:
            log_event(
                logging.WARNING,
                "incident_redis_save_failed",
                incident_id=incident.incident_id,
                error_type=type(exc).__name__,
            )

    def evaluate_once(self) -> list[DetectedIncident]:
        snapshot = self._snapshot_fn()
        created: list[DetectedIncident] = []
        for node in snapshot.get("nodes", []):
            comp_id = node.get("component_id") or node.get("id")
            status = node.get("status", "healthy")
            if not comp_id:
                continue
            prev = self._previous_status.get(comp_id, "healthy")
            self._previous_status[comp_id] = status
            if prev == "healthy" and status in {"degraded", "unhealthy"}:
                failure_type = self._infer_failure_type(node)
                if self._has_open_incident(comp_id, failure_type):
                    continue
                incident = DetectedIncident(
                    incident_id=str(uuid4()),
                    component_id=comp_id,
                    failure_type=failure_type,
                    severity="critical" if status == "unhealthy" else "warning",
                    evidence={
                        "status": status,
                        "latency_ms": node.get("latency_ms"),
                        "error_rate": node.get("error_rate"),
                        "cpu_percent": node.get("cpu_percent"),
                    },
                    detected_at=datetime.now(timezone.utc).isoformat(),
                )
                self._incidents.insert(0, incident)
                self._save_incident(incident, is_new=True)
                created.append(incident)
                log_event(
                    logging.WARNING,
                    "incident_auto_detected",
                    incident_id=incident.incident_id,
                    component_id=comp_id,
                    failure_type=failure_type,
                    severity=incident.severity,
                )
                if self._auto_investigate:
                    self._trigger_investigation(incident)
        return created

    def _has_open_incident(self, component_id: str, failure_type: str) -> bool:
        try:
            client = self._get_redis()
            acquired = client.set(
                f"detected_incidents:open:{component_id}:{failure_type}",
                "1",
                nx=True,
            )
            return not bool(acquired)
        except (RedisError, Exception):
            return any(
                inc.component_id == component_id
                and inc.failure_type == failure_type
                and inc.resolution_status == "open"
                for inc in self._incidents
            )

    def resolve_incident(self, incident_id: str) -> DetectedIncident | None:
        incidents = self.list_incidents()
        target = next((inc for inc in incidents if inc.incident_id == incident_id), None)
        if target is None:
            return None
        target.resolution_status = "resolved"
        self._save_incident(target)
        try:
            client = self._get_redis()
            client.delete(f"detected_incidents:open:{target.component_id}:{target.failure_type}")
        except (RedisError, Exception):
            pass
        return target

    @staticmethod
    def _infer_failure_type(node: dict[str, Any]) -> str:
        if (node.get("error_rate") or 0) >= settings.topology_error_rate_degraded:
            return "connection_failure"
        if (node.get("cpu_percent") or 0) >= settings.topology_cpu_degraded_percent:
            return "cpu_saturation"
        return "high_latency"

    def _trigger_investigation(self, incident: DetectedIncident) -> None:
        if incident.investigation_status in {"in_progress", "completed"}:
            return
        try:
            client = self._get_redis()
            if not client.set(
                f"detected_incidents:inv_lock:{incident.incident_id}",
                "1",
                nx=True,
                ex=300,
            ):
                return
            if self._cooldown_seconds > 0 and not client.set(
                f"detected_incidents:cooldown:{incident.component_id}:{incident.failure_type}",
                "1",
                nx=True,
                ex=max(1, int(self._cooldown_seconds)),
            ):
                return
        except (RedisError, Exception):
            now = monotonic()
            if self._last_investigation_at and (now - self._last_investigation_at) < self._cooldown_seconds:
                return
            self._last_investigation_at = now
        incident.investigation_status = "in_progress"
        self._save_incident(incident)
        prompt = (
            f"Auto-detected {incident.severity} {incident.failure_type} on "
            f"{incident.component_id}. Investigate."
        )
        for attempt in range(2):
            try:
                investigator = self._investigator_factory()
                result = investigator.investigate(InvestigationRequest(incident=prompt))
                incident.investigation_status = "completed"
                incident.root_cause = result.root_cause.value
                incident.approval_status = (
                    result.approval_package.approval_status if result.approval_package else "pending"
                )
                incident.investigation_result = result.model_dump()
                self._save_incident(incident)
                return
            except Exception as exc:
                log_event(
                    logging.ERROR,
                    "auto_investigation_failed",
                    incident_id=incident.incident_id,
                    attempt=attempt + 1,
                    error_type=type(exc).__name__,
                )
        incident.investigation_status = "failed"
        self._save_incident(incident)

    async def run_loop(self, interval_seconds: float) -> None:
        while True:
            try:
                await asyncio.to_thread(self.evaluate_once)
            except Exception as exc:
                log_event(
                    logging.ERROR,
                    "incident_detector_loop_error",
                    error_type=type(exc).__name__,
                )
            await asyncio.sleep(interval_seconds)


incident_detector = IncidentDetector()
