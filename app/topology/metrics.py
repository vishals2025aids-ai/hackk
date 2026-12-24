from dataclasses import dataclass
from math import isfinite

import httpx

from app.core.config import settings
from app.topology.definitions import ComponentDefinition


@dataclass(frozen=True)
class MetricQuery:
    name: str
    expression: str
    multiplier: float = 1.0


def _queries(component: ComponentDefinition) -> tuple[MetricQuery, ...]:
    component_id = component.component_id
    if component.component_type == "api":
        selector = f'component_id="{component_id}",endpoint=~"/products|/orders|/checkout"'
        return (
            MetricQuery(
                "request_rate_per_second",
                f"sum(rate(http_requests_total{{{selector}}}[5m]))",
            ),
            MetricQuery(
                "average_latency_ms",
                "sum(rate(http_request_duration_seconds_sum"
                f"{{{selector}}}[5m])) / "
                "sum(rate(http_request_duration_seconds_count"
                f"{{{selector}}}[5m]))",
                1000,
            ),
            MetricQuery(
                "error_rate",
                "sum(rate(http_requests_total"
                f'{{{selector},status_code=~"5.."}}[5m])) / '
                "sum(rate(http_requests_total"
                f"{{{selector}}}[5m]))",
            ),
            MetricQuery(
                "cpu_percent",
                f'sum(rate(process_cpu_seconds_total{{api_instance="{component_id}"}}[5m]))',
                100,
            ),
            MetricQuery(
                "memory_mb",
                f'process_resident_memory_bytes{{api_instance="{component_id}"}}',
                1 / 1_048_576,
            ),
        )
    if component.component_type == "cache":
        selector = f'redis_node="{component_id}"'
        return (
            MetricQuery(
                "operation_rate_per_second",
                f"sum(rate(redis_operations_total{{{selector}}}[5m]))",
            ),
            MetricQuery(
                "average_operation_latency_ms",
                f"sum(rate(redis_operation_duration_seconds_sum{{{selector}}}[5m])) / "
                f"sum(rate(redis_operation_duration_seconds_count{{{selector}}}[5m]))",
                1000,
            ),
            MetricQuery("errors_last_5m", f"sum(increase(redis_errors_total{{{selector}}}[5m]))"),
            MetricQuery(
                "cache_hits_last_5m",
                f"sum(increase(redis_cache_hits_total{{{selector}}}[5m]))",
            ),
            MetricQuery(
                "cache_misses_last_5m",
                f"sum(increase(redis_cache_misses_total{{{selector}}}[5m]))",
            ),
        )
    if component.component_type == "database":
        selector = f'database_node="{component_id}"'
        return (
            MetricQuery(
                "query_rate_per_second",
                f"sum(rate(db_queries_total{{{selector}}}[5m]))",
            ),
            MetricQuery(
                "average_query_latency_ms",
                f"sum(rate(db_query_duration_seconds_sum{{{selector}}}[5m])) / "
                f"sum(rate(db_query_duration_seconds_count{{{selector}}}[5m]))",
                1000,
            ),
            MetricQuery(
                "query_errors_last_5m",
                f"sum(increase(db_query_errors_total{{{selector}}}[5m]))",
            ),
        )
    # Nginx has no exporter in this phase. These are explicitly aggregate backend proxies.
    business_selector = 'endpoint=~"/products|/orders|/checkout"'
    return (
        MetricQuery(
            "request_rate_per_second",
            f"sum(rate(http_requests_total{{{business_selector}}}[5m]))",
        ),
        MetricQuery(
            "average_upstream_latency_ms",
            f"sum(rate(http_request_duration_seconds_sum{{{business_selector}}}[5m])) / "
            "sum(rate(http_request_duration_seconds_count"
            f"{{{business_selector}}}[5m]))",
            1000,
        ),
        MetricQuery(
            "backend_error_rate",
            "sum(rate(http_requests_total"
            f'{{{business_selector},status_code=~"5.."}}[5m])) / '
            "sum(rate(http_requests_total"
            f"{{{business_selector}}}[5m]))",
        ),
        MetricQuery(
            "backend_errors_last_5m",
            f'sum(increase(http_requests_total{{{business_selector},status_code=~"5.."}}[5m]))',
        ),
    )


def summarized_metrics(
    component: ComponentDefinition,
    time_window: str = "5m",
) -> dict[str, float | bool | None]:
    values: dict[str, float | bool | None] = {"metrics_available": True}
    try:
        with httpx.Client(timeout=settings.prometheus_query_timeout_seconds) as client:
            for query in _queries(component):
                response = client.get(
                    f"{settings.prometheus_url.rstrip('/')}/api/v1/query",
                    params={"query": query.expression.replace("[5m]", f"[{time_window}]")},
                )
                response.raise_for_status()
                payload = response.json()
                results = payload.get("data", {}).get("result", [])
                raw_value = results[0]["value"][1] if results else 0
                value = float(raw_value) * query.multiplier
                values[query.name] = round(value, 3) if isfinite(value) else 0.0
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return {"metrics_available": False}
    return values
