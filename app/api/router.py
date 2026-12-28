from fastapi import APIRouter, Depends, HTTPException, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.redis import get_redis_client
from app.db.session import get_read_db, get_write_db
from app.schemas.checkout import CheckoutRequest
from app.schemas.deployment import DeploymentResponse
from app.schemas.health import ComponentHealthResponse, HealthResponse
from app.schemas.order import OrderResponse
from app.schemas.product import ProductResponse
from app.services.checkout import (
    InsufficientInventoryError,
    ProductNotFoundError,
    checkout,
)
from app.services.health import check_component_health, check_dependencies
from app.services.orders import list_orders
from app.services.products import get_products

api_router = APIRouter()


@api_router.get("/live")
def live() -> dict[str, str]:
    """Process liveness; dependency health remains available at /health."""
    return {
        "status": "healthy",
        "instance_id": settings.instance_id,
        "component_id": settings.component_id,
    }


@api_router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(
        content=generate_latest(),
        headers={"Content-Type": CONTENT_TYPE_LATEST},
    )


@api_router.get("/deployment", response_model=DeploymentResponse)
def deployment() -> DeploymentResponse:
    return DeploymentResponse(
        app_version=settings.app_version,
        deployment_id=settings.deployment_id,
        git_commit=settings.git_commit,
        environment=settings.environment,
        instance_id=settings.instance_id,
        component_id=settings.component_id,
    )


@api_router.get("/health", response_model=HealthResponse)
def health(
    response: Response,
    db: Session = Depends(get_write_db),
    redis_client: Redis = Depends(get_redis_client),
) -> HealthResponse:
    result = check_dependencies(db, redis_client)
    if result.status != "healthy":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


@api_router.get("/components/health", response_model=ComponentHealthResponse)
def components_health(
    redis_client: Redis = Depends(get_redis_client),
) -> ComponentHealthResponse:
    return check_component_health(redis_client)


@api_router.get("/products", response_model=list[ProductResponse])
def products(
    db: Session = Depends(get_read_db),
    redis_client: Redis = Depends(get_redis_client),
) -> list[ProductResponse]:
    try:
        return get_products(db, redis_client, settings.product_cache_ttl_seconds)
    except RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis is unavailable",
        ) from exc


@api_router.get("/orders", response_model=list[OrderResponse])
def orders(db: Session = Depends(get_read_db)) -> list[OrderResponse]:
    return list_orders(db)


@api_router.post(
    "/checkout",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_checkout(
    request: CheckoutRequest,
    db: Session = Depends(get_write_db),
    redis_client: Redis = Depends(get_redis_client),
) -> OrderResponse:
    try:
        return checkout(db, redis_client, request)
    except ProductNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InsufficientInventoryError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis is unavailable; checkout was not completed",
        ) from exc


@api_router.get("/incidents/detected")
def list_detected_incidents() -> list[dict[str, object]]:
    from app.incidents.detector import incident_detector

    return [incident.model_dump() for incident in incident_detector.list_incidents()]


@api_router.post("/incidents/detected/{incident_id}/resolve")
def resolve_detected_incident(incident_id: str) -> dict[str, object]:
    from app.incidents.detector import incident_detector

    resolved = incident_detector.resolve_incident(incident_id)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Detected incident not found",
        )
    return resolved.model_dump()
