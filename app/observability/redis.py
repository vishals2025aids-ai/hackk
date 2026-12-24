import logging
from collections.abc import Callable
from time import perf_counter
from typing import Any

from redis.exceptions import RedisError

from app.core.config import settings
from app.incidents.injectors import inject_redis_failure
from app.observability.logging import log_event
from app.observability.metrics import (
    REDIS_CACHE_HITS_TOTAL,
    REDIS_CACHE_MISSES_TOTAL,
    REDIS_ERRORS_TOTAL,
    REDIS_OPERATION_DURATION_SECONDS,
    REDIS_OPERATIONS_TOTAL,
)


def observe_redis_operation[T](operation: str, callback: Callable[..., T], *args: Any) -> T:
    started_at = perf_counter()
    labels = {
        "component_id": settings.component_id,
        "redis_node": settings.redis_component_id,
    }
    REDIS_OPERATIONS_TOTAL.labels(operation=operation, **labels).inc()
    succeeded = False
    try:
        inject_redis_failure(operation)
        result = callback(*args)
        succeeded = True
        return result
    except RedisError as exc:
        duration_ms = round((perf_counter() - started_at) * 1000, 3)
        REDIS_ERRORS_TOTAL.labels(operation=operation, **labels).inc()
        log_event(
            logging.ERROR,
            "redis_operation_failed",
            redis_operation=operation,
            redis_node=settings.redis_component_id,
            duration_ms=duration_ms,
            exception_type=type(exc).__name__,
            error_message=str(exc),
        )
        raise
    finally:
        duration_seconds = perf_counter() - started_at
        REDIS_OPERATION_DURATION_SECONDS.labels(operation=operation, **labels).observe(
            duration_seconds
        )
        if succeeded:
            log_event(
                logging.INFO,
                "redis_operation_completed",
                redis_operation=operation,
                redis_node=settings.redis_component_id,
                duration_ms=round(duration_seconds * 1000, 3),
            )


def record_cache_hit(cache: str) -> None:
    REDIS_CACHE_HITS_TOTAL.labels(
        component_id=settings.component_id,
        redis_node=settings.redis_component_id,
        cache=cache,
    ).inc()
    log_event(logging.INFO, "redis_cache_hit", cache=cache)


def record_cache_miss(cache: str) -> None:
    REDIS_CACHE_MISSES_TOTAL.labels(
        component_id=settings.component_id,
        redis_node=settings.redis_component_id,
        cache=cache,
    ).inc()
    log_event(logging.INFO, "redis_cache_miss", cache=cache)
