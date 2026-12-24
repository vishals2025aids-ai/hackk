import math
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel

from app.ai.tools.base import ToolExecutionError
from app.core.config import settings

_DEFAULT_WINDOW = "5m"


def _window_from_start(window_started_at: datetime | None) -> str:
    if window_started_at is None:
        return _DEFAULT_WINDOW
    elapsed_seconds = math.ceil((datetime.now(UTC) - window_started_at).total_seconds())
    return f"{max(5, min(elapsed_seconds, 300))}s"


def _query_prometheus(query: str) -> list[dict[str, Any]]:
    try:
        response = httpx.get(
            f"{settings.prometheus_url.rstrip('/')}/api/v1/query",
            params={"query": query},
            timeout=settings.prometheus_query_timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") != "success":
            raise ValueError("Prometheus query was not successful")
        result = payload.get("data", {}).get("result", [])
        if not isinstance(result, list):
            raise ValueError("Prometheus returned an invalid result")
        return result
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise ToolExecutionError("Recent metrics are temporarily unavailable") from exc


def _sample_value(sample: dict[str, Any]) -> float:
    try:
        value = float(sample["value"][1])
        return value if math.isfinite(value) else 0.0
    except (KeyError, IndexError, TypeError, ValueError):
        return 0.0


def _scalar(query: str) -> float:
    return sum(_sample_value(sample) for sample in _query_prometheus(query))


def get_recent_metrics(
    _: BaseModel,
    *,
    window_started_at: datetime | None = None,
) -> dict[str, Any]:
    window = _window_from_start(window_started_at)
    request_samples = _query_prometheus(
        f"sum(increase(http_requests_total[{window}])) by (endpoint, status_code)"
    )
    latency_samples = _query_prometheus(
        f"1000 * sum(increase(http_request_duration_seconds_sum[{window}])) by (endpoint) "
        f"/ clamp_min(sum(increase(http_request_duration_seconds_count[{window}])) "
        "by (endpoint), 1)"
    )

    endpoints: dict[str, dict[str, float]] = {}
    total_requests = 0.0
    total_errors = 0.0
    for sample in request_samples:
        labels = sample.get("metric", {})
        endpoint = labels.get("endpoint", "unknown")
        if not isinstance(endpoint, str) or endpoint.startswith("/internal"):
            continue
        value = _sample_value(sample)
        status_code = str(labels.get("status_code", ""))
        endpoint_summary = endpoints.setdefault(
            endpoint,
            {"requests": 0.0, "errors": 0.0, "avg_latency_ms": 0.0},
        )
        endpoint_summary["requests"] += value
        total_requests += value
        if status_code.startswith("5"):
            endpoint_summary["errors"] += value
            total_errors += value

    for sample in latency_samples:
        endpoint = sample.get("metric", {}).get("endpoint", "unknown")
        if endpoint in endpoints:
            endpoints[endpoint]["avg_latency_ms"] = round(_sample_value(sample), 3)

    for values in endpoints.values():
        values["requests"] = round(values["requests"], 3)
        values["errors"] = round(values["errors"], 3)

    db_average_ms = _scalar(
        f"1000 * sum(increase(db_query_duration_seconds_sum[{window}])) "
        f"/ clamp_min(sum(increase(db_query_duration_seconds_count[{window}])), 1)"
    )
    cpu_percent = _scalar(f"100 * rate(process_cpu_seconds_total[{window}])")
    memory_bytes = _scalar("process_resident_memory_bytes")

    return {
        "window": window,
        "http": {
            "endpoints": endpoints,
            "total_requests": round(total_requests, 3),
            "error_rate": round(total_errors / total_requests, 4) if total_requests else 0.0,
        },
        "database": {
            "avg_query_ms": round(db_average_ms, 3),
            "query_errors": round(_scalar(f"sum(increase(db_query_errors_total[{window}]))"), 3),
        },
        "redis": {
            "errors": round(_scalar(f"sum(increase(redis_errors_total[{window}]))"), 3),
            "cache_hits": round(_scalar(f"sum(increase(redis_cache_hits_total[{window}]))"), 3),
            "cache_misses": round(_scalar(f"sum(increase(redis_cache_misses_total[{window}]))"), 3),
        },
        "process": {
            "cpu_percent": round(cpu_percent, 3),
            "memory_mb": round(memory_bytes / 1024 / 1024, 3),
        },
    }
