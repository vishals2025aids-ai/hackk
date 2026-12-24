import hashlib
import logging
from time import perf_counter, sleep

from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.incidents.manager import incident_manager
from app.incidents.models import FailureType, IncidentType
from app.observability.logging import log_event
from app.observability.metrics import API_CPU_WORKLOAD_TOTAL


def inject_slow_database(db: Session) -> None:
    """Compatibility effect for the unchanged legacy evaluation scenarios."""
    if not incident_manager.is_enabled(IncidentType.SLOW_DATABASE):
        return

    delay_seconds = settings.slow_database_delay_seconds
    incident_manager.record_injection(
        IncidentType.SLOW_DATABASE,
        delay_seconds=delay_seconds,
    )
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_sleep(:delay_seconds)"), {"delay_seconds": delay_seconds})
    else:
        sleep(delay_seconds)


def inject_redis_failure(operation: str) -> None:
    failure = incident_manager.active_failure(settings.redis_component_id)
    if failure is None:
        return

    incident_manager.record_injection(
        settings.redis_component_id,
        failure,
        redis_operation=operation,
    )
    if failure == FailureType.HIGH_LATENCY:
        started_at = perf_counter()
        sleep(settings.redis_failure_delay_seconds)
        log_event(
            logging.WARNING,
            "redis_operation_slow",
            redis_node=settings.redis_component_id,
            redis_operation=operation,
            duration_ms=round((perf_counter() - started_at) * 1000, 3),
        )
        return
    if failure == FailureType.CONNECTION_FAILURE:
        raise RedisConnectionError("Redis connection unavailable")


def run_cpu_workload() -> tuple[int, str | None, float]:
    started_at = perf_counter()
    failure = incident_manager.active_failure(settings.component_id)
    legacy_enabled = incident_manager.is_enabled(IncidentType.CPU_SATURATION)
    if failure != FailureType.CPU_SATURATION and not legacy_enabled:
        return 0, None, round((perf_counter() - started_at) * 1000, 3)

    iterations = settings.cpu_workload_iterations
    incident_manager.record_injection(
        settings.component_id,
        FailureType.CPU_SATURATION,
        iterations=iterations,
    )
    digest = b"ai-incident-response-engineer"
    for index in range(iterations):
        digest = hashlib.sha256(digest + bytes((index & 0xFF,))).digest()
    duration_ms = round((perf_counter() - started_at) * 1000, 3)
    API_CPU_WORKLOAD_TOTAL.labels(
        component_id=settings.component_id,
        instance_id=settings.instance_id,
    ).inc()
    log_event(
        logging.WARNING,
        "api_cpu_workload",
        component_id=settings.component_id,
        instance_id=settings.instance_id,
        duration_ms=duration_ms,
        iterations=iterations,
    )
    return iterations, digest.hex(), duration_ms
