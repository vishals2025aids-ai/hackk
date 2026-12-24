import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query, status

from app.ai.tools.base import EmptyToolArguments, ToolExecutionError
from app.ai.tools.metrics import get_recent_metrics
from app.core.config import settings
from app.observability.schemas import MetricPoint, MetricsTimeSeriesResponse

observability_router = APIRouter(prefix="/observability", tags=["observability"])

_TIME_SERIES_QUERIES = {
    "http_latency_ms": (
        "1000 * sum(rate(http_request_duration_seconds_sum[1m])) "
        "/ clamp_min(sum(rate(http_request_duration_seconds_count[1m])), 0.001)"
    ),
    "db_query_ms": (
        "1000 * sum(rate(db_query_duration_seconds_sum[1m])) "
        "/ clamp_min(sum(rate(db_query_duration_seconds_count[1m])), 0.001)"
    ),
    "redis_errors_per_second": "sum(rate(redis_errors_total[1m]))",
    "redis_cache_hits_per_second": "sum(rate(redis_cache_hits_total[1m]))",
    "redis_cache_misses_per_second": "sum(rate(redis_cache_misses_total[1m]))",
    "cpu_percent": "100 * rate(process_cpu_seconds_total[1m])",
}


def query_prometheus_range(
    query: str,
    *,
    start: datetime,
    end: datetime,
    step_seconds: int,
) -> list[dict[str, Any]]:
    try:
        response = httpx.get(
            f"{settings.prometheus_url.rstrip('/')}/api/v1/query_range",
            params={
                "query": query,
                "start": start.timestamp(),
                "end": end.timestamp(),
                "step": step_seconds,
            },
            timeout=settings.prometheus_query_timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        results = payload.get("data", {}).get("result", [])
        if payload.get("status") != "success" or not isinstance(results, list):
            raise ValueError("Prometheus returned an invalid range response")
        return results
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise ToolExecutionError("Metrics history is temporarily unavailable") from exc


def _points_from_results(results: list[dict[str, Any]]) -> list[MetricPoint]:
    values_by_timestamp: dict[float, float] = defaultdict(float)
    for result in results:
        for sample in result.get("values", []):
            try:
                timestamp = float(sample[0])
                value = float(sample[1])
            except (IndexError, TypeError, ValueError):
                continue
            if math.isfinite(timestamp) and math.isfinite(value):
                values_by_timestamp[timestamp] += value
    return [
        MetricPoint(timestamp=datetime.fromtimestamp(timestamp, UTC), value=round(value, 4))
        for timestamp, value in sorted(values_by_timestamp.items())
    ]


@observability_router.get("/summary")
def metrics_summary() -> dict[str, Any]:
    try:
        return get_recent_metrics(EmptyToolArguments())
    except ToolExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Metrics summary is temporarily unavailable",
        ) from exc


@observability_router.get(
    "/timeseries",
    response_model=MetricsTimeSeriesResponse,
)
def metrics_timeseries(
    minutes: int = Query(default=15, ge=5, le=60),
) -> MetricsTimeSeriesResponse:
    end = datetime.now(UTC)
    start = end - timedelta(minutes=minutes)
    step_seconds = max(5, math.ceil(minutes * 60 / 120))
    try:
        series = {
            name: _points_from_results(
                query_prometheus_range(
                    query,
                    start=start,
                    end=end,
                    step_seconds=step_seconds,
                )
            )
            for name, query in _TIME_SERIES_QUERIES.items()
        }
    except ToolExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Metrics history is temporarily unavailable",
        ) from exc
    return MetricsTimeSeriesResponse(
        window_minutes=minutes,
        step_seconds=step_seconds,
        series=series,
    )
