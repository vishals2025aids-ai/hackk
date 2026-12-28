from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ai.schemas import ComponentId, TimeWindow
from app.core.config import settings
from app.db.redis import redis_client
from app.services.health import check_component_health
from app.topology.definitions import COMPONENTS, ComponentDefinition
from app.topology.metrics import summarized_metrics

ComparableMetric = Literal[
    "request_rate_per_second",
    "latency_ms",
    "error_rate",
    "cpu_percent",
    "memory_mb",
    "error_count",
    "cache_hits",
    "cache_misses",
]


class StrictArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComponentArguments(StrictArguments):
    component_id: ComponentId


class ComponentMetricsArguments(ComponentArguments):
    time_window: TimeWindow = "5m"


class CompareComponentsArguments(StrictArguments):
    component_ids: list[ComponentId] = Field(min_length=1, max_length=7)
    metrics: list[ComparableMetric] = Field(default_factory=list, max_length=8)
    time_window: TimeWindow = "5m"

    @model_validator(mode="after")
    def unique_components(self) -> "CompareComponentsArguments":
        if len(self.component_ids) != len(set(self.component_ids)):
            raise ValueError("component_ids must be unique")
        return self


def _normalized_metrics(
    component: ComponentDefinition,
    time_window: str,
) -> dict[str, float | bool | None]:
    raw = summarized_metrics(component, time_window)
    available = bool(raw.get("metrics_available"))
    if component.component_type == "api":
        values = {
            "request_rate_per_second": raw.get("request_rate_per_second"),
            "latency_ms": raw.get("average_latency_ms"),
            "error_rate": raw.get("error_rate"),
            "cpu_percent": raw.get("cpu_percent"),
            "memory_mb": raw.get("memory_mb"),
        }
    elif component.component_type == "database":
        values = {
            "request_rate_per_second": raw.get("query_rate_per_second"),
            "latency_ms": raw.get("average_query_latency_ms"),
            "error_count": raw.get("query_errors_last_5m"),
        }
    elif component.component_type == "cache":
        values = {
            "request_rate_per_second": raw.get("operation_rate_per_second"),
            "latency_ms": raw.get("average_operation_latency_ms"),
            "error_count": raw.get("errors_last_5m"),
            "cache_hits": raw.get("cache_hits_last_5m"),
            "cache_misses": raw.get("cache_misses_last_5m"),
        }
    else:
        values = {
            "request_rate_per_second": raw.get("request_rate_per_second"),
            "latency_ms": raw.get("average_upstream_latency_ms"),
            "error_rate": raw.get("backend_error_rate"),
            "error_count": raw.get("backend_errors_last_5m"),
        }
    return {"metrics_available": available, **values}


def get_component_metrics(arguments: BaseModel) -> dict[str, Any]:
    filters = ComponentMetricsArguments.model_validate(arguments.model_dump())
    component = COMPONENTS[filters.component_id]
    return {
        "component_id": component.component_id,
        "component_type": component.component_type,
        "time_window": filters.time_window,
        "metrics": _normalized_metrics(component, filters.time_window),
    }


def compare_components(arguments: BaseModel) -> dict[str, Any]:
    filters = CompareComponentsArguments.model_validate(arguments.model_dump())
    component_types = {COMPONENTS[item].component_type for item in filters.component_ids}
    comparisons = []
    for component_id in filters.component_ids:
        component = COMPONENTS[component_id]
        values = _normalized_metrics(component, filters.time_window)
        selected = (
            {name: values.get(name) for name in filters.metrics} if filters.metrics else values
        )
        comparisons.append({"component_id": component_id, "metrics": selected})
    if len(filters.component_ids) == 1:
        return {
            "time_window": filters.time_window,
            "comparison_performed": False,
            "note": "Single component provided; returning component metrics without peer comparison.",
            "components": comparisons,
        }
    return {
        "time_window": filters.time_window,
        "peer_types_match": len(component_types) == 1,
        "components": comparisons,
    }


def _load_balancer_availability() -> str:
    try:
        response = httpx.get(
            f"{settings.load_balancer_url.rstrip('/')}/live",
            timeout=settings.topology_health_timeout_seconds,
        )
        return "healthy" if response.status_code == 200 else "unhealthy"
    except httpx.HTTPError:
        return "unhealthy"


def _observed_status(
    component: ComponentDefinition,
    availability: str,
    metrics: dict[str, float | bool | None],
) -> str:
    if availability != "healthy":
        return "unhealthy"
    if not metrics.get("metrics_available"):
        return "healthy"
    error_rate = float(metrics.get("error_rate") or 0)
    error_count = float(metrics.get("error_count") or 0)
    latency = float(metrics.get("latency_ms") or 0)
    if component.component_type == "load_balancer" and error_rate >= 0.2:
        return "unhealthy"
    if error_rate >= settings.topology_error_rate_degraded or error_count > 0:
        return "degraded"
    if component.component_type in {"api", "load_balancer"} and (
        latency >= settings.topology_api_latency_degraded_ms
        or float(metrics.get("cpu_percent") or 0) >= settings.topology_cpu_degraded_percent
    ):
        return "degraded"
    if component.component_type == "database" and (
        latency >= settings.topology_database_latency_degraded_ms
    ):
        return "degraded"
    if component.component_type == "cache" and (
        latency >= settings.topology_redis_latency_degraded_ms
    ):
        return "degraded"
    return "healthy"


def get_component_health(arguments: BaseModel) -> dict[str, Any]:
    filters = ComponentArguments.model_validate(arguments.model_dump())
    component = COMPONENTS[filters.component_id]
    observed_health = check_component_health(redis_client).components
    availability = (
        _load_balancer_availability()
        if component.component_type == "load_balancer"
        else observed_health.get(component.component_id, "unknown")
    )
    metrics = _normalized_metrics(component, "5m")
    return {
        "component_id": component.component_id,
        "component_type": component.component_type,
        "status": _observed_status(component, availability, metrics),
        "recent_availability": availability,
        "error_summary": {
            key: value
            for key, value in metrics.items()
            if key in {"error_rate", "error_count", "metrics_available"}
        },
    }
