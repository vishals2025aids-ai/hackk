import httpx
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.routing import DatabaseRouter, database_router
from app.observability.redis import observe_redis_operation
from app.schemas.health import ComponentHealthResponse, HealthResponse, HealthState


def check_dependencies(db: Session, redis_client: Redis) -> HealthResponse:
    database_status = "healthy"
    redis_status = "healthy"

    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        database_status = "unhealthy"

    try:
        observe_redis_operation("ping", redis_client.ping)
    except RedisError:
        redis_status = "unhealthy"

    overall_status = (
        "healthy" if database_status == "healthy" and redis_status == "healthy" else "unhealthy"
    )
    return HealthResponse(
        status=overall_status,
        database=database_status,
        redis=redis_status,
        instance_id=settings.instance_id,
        component_id=settings.component_id,
        database_node=str(db.info.get("database_node", settings.write_database_node_id)),
    )


def _probe_api(url: str | None) -> HealthState:
    if not url:
        return "unknown"
    try:
        response = httpx.get(f"{url.rstrip('/')}/live", timeout=2.0)
        payload = response.json()
        return (
            "healthy"
            if response.status_code == 200 and payload.get("status") == "healthy"
            else "unhealthy"
        )
    except (httpx.HTTPError, ValueError, TypeError):
        return "unhealthy"


def check_component_health(
    redis_client: Redis,
    router: DatabaseRouter = database_router,
) -> ComponentHealthResponse:
    api_urls = {
        "api-1": settings.api_1_url,
        "api-2": settings.api_2_url,
    }
    components: dict[str, HealthState] = {}
    for component_id, url in api_urls.items():
        components[component_id] = (
            "healthy" if component_id == settings.instance_id else _probe_api(url)
        )

    configured_database_nodes = {node.node_id: node for node in router.all_nodes()}
    for node_id in ("db-1", "db-2", "db-3"):
        node = configured_database_nodes.get(node_id)
        if node is None:
            components[node_id] = "unknown"
            continue
        try:
            with node.session_factory() as db:
                db.execute(text("SELECT 1"))
            components[node_id] = "healthy"
        except SQLAlchemyError:
            components[node_id] = "unhealthy"

    try:
        observe_redis_operation("ping", redis_client.ping)
        components[settings.redis_component_id] = "healthy"
    except RedisError:
        components[settings.redis_component_id] = "unhealthy"

    required_components = ("api-1", "api-2", "redis-1", "db-1", "db-2", "db-3")
    overall: HealthState = (
        "healthy"
        if all(components.get(component) == "healthy" for component in required_components)
        else "unhealthy"
    )
    return ComponentHealthResponse(
        status=overall,
        observed_by=settings.instance_id,
        components=components,
    )
