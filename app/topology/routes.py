from fastapi import APIRouter, Depends, HTTPException, status
from redis import Redis

from app.db.redis import get_redis_client
from app.topology.schemas import ComponentDetail, TopologyResponse
from app.topology.service import get_component, get_topology

topology_router = APIRouter(tags=["topology"])


@topology_router.get("/topology", response_model=TopologyResponse)
def topology(redis_client: Redis = Depends(get_redis_client)) -> TopologyResponse:
    return get_topology(redis_client)


@topology_router.get("/components/{component_id}", response_model=ComponentDetail)
def component(
    component_id: str,
    redis_client: Redis = Depends(get_redis_client),
) -> ComponentDetail:
    result = get_component(component_id, redis_client)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown component: {component_id}",
        )
    return result
