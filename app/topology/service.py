import httpx
from redis import Redis

from app.core.config import settings
from app.incidents.manager import incident_manager
from app.incidents.models import FailureType
from app.services.health import check_component_health
from app.topology.definitions import COMPONENTS, EDGES, ComponentDefinition
from app.topology.metrics import summarized_metrics
from app.topology.schemas import ComponentDetail, TopologyNode, TopologyResponse, TopologyStatus


def _load_balancer_health() -> str:
    try:
        response = httpx.get(
            f"{settings.load_balancer_url.rstrip('/')}/live",
            timeout=settings.topology_health_timeout_seconds,
        )
        return "healthy" if response.status_code == 200 else "unhealthy"
    except httpx.HTTPError:
        return "unhealthy"


def _statuses(redis_client: Redis) -> dict[str, str]:
    health = check_component_health(redis_client)
    return {"load-balancer": _load_balancer_health(), **health.components}


def _status(
    component: ComponentDefinition,
    dependency_status: str,
    metrics: dict[str, float | bool | None],
) -> TopologyStatus:
    active_failure = incident_manager.active_failure(component.component_id)
    if active_failure in (FailureType.CONNECTION_FAILURE, FailureType.BACKEND_FAILURE):
        return "unhealthy"
    if active_failure in (FailureType.HIGH_LATENCY, FailureType.CPU_SATURATION):
        return "degraded"
    if dependency_status != "healthy":
        return "unhealthy"
    if not metrics.get("metrics_available"):
        return "healthy"

    error_rate = float(metrics.get("error_rate") or metrics.get("backend_error_rate") or 0)
    cpu_percent = float(metrics.get("cpu_percent") or 0)
    if error_rate >= settings.topology_error_rate_degraded:
        return "degraded"
    if component.component_type == "api" and (
        float(metrics.get("average_latency_ms") or 0) >= settings.topology_api_latency_degraded_ms
        or cpu_percent >= settings.topology_cpu_degraded_percent
    ):
        return "degraded"
    if component.component_type == "load_balancer" and (
        float(metrics.get("average_upstream_latency_ms") or 0)
        >= settings.topology_api_latency_degraded_ms
    ):
        return "degraded"
    if component.component_type == "cache" and (
        float(metrics.get("average_operation_latency_ms") or 0)
        >= settings.topology_redis_latency_degraded_ms
        or float(metrics.get("errors_last_5m") or 0) > 0
    ):
        return "degraded"
    if component.component_type == "database" and (
        float(metrics.get("average_query_latency_ms") or 0)
        >= settings.topology_database_latency_degraded_ms
        or float(metrics.get("query_errors_last_5m") or 0) > 0
    ):
        return "degraded"
    return "healthy"


def get_topology(redis_client: Redis) -> TopologyResponse:
    health = _statuses(redis_client)
    nodes = []
    for component in COMPONENTS.values():
        metrics = summarized_metrics(component)
        nodes.append(
            TopologyNode(
                component_id=component.component_id,
                component_type=component.component_type,
                display_name=component.display_name,
                status=_status(component, health.get(component.component_id, "unknown"), metrics),
                metadata=component.metadata,
            )
        )
    return TopologyResponse(nodes=nodes, edges=list(EDGES))


def get_component(component_id: str, redis_client: Redis) -> ComponentDetail | None:
    component = COMPONENTS.get(component_id)
    if component is None:
        return None
    health = _statuses(redis_client)
    metrics = summarized_metrics(component)
    upstream = [edge.source for edge in EDGES if edge.target == component_id]
    downstream = [edge.target for edge in EDGES if edge.source == component_id]
    metadata = dict(component.metadata)
    if component.component_type == "load_balancer":
        metadata["metrics_scope"] = "aggregate API telemetry; no Nginx exporter in Phase B"
    return ComponentDetail(
        component_id=component.component_id,
        component_type=component.component_type,
        display_name=component.display_name,
        status=_status(component, health.get(component_id, "unknown"), metrics),
        metadata=metadata,
        upstream_components=upstream,
        downstream_components=downstream,
        metrics=metrics,
    )
