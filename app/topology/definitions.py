from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from app.topology.schemas import ComponentType, TopologyEdge


@dataclass(frozen=True)
class ComponentDefinition:
    component_id: str
    component_type: ComponentType
    display_name: str
    metadata: dict[str, Any]


_COMPONENTS = (
    ComponentDefinition(
        "load-balancer",
        "load_balancer",
        "Load Balancer",
        {"implementation": "nginx", "algorithm": "round_robin", "role": "entrypoint"},
    ),
    ComponentDefinition("api-1", "api", "API-1", {"instance_id": "api-1"}),
    ComponentDefinition("api-2", "api", "API-2", {"instance_id": "api-2"}),
    ComponentDefinition("redis-1", "cache", "Redis-1", {"role": "shared_cache"}),
    ComponentDefinition("db-1", "database", "DB-1", {"role": "write"}),
    ComponentDefinition("db-2", "database", "DB-2", {"role": "read"}),
    ComponentDefinition("db-3", "database", "DB-3", {"role": "read"}),
)

COMPONENTS = MappingProxyType({item.component_id: item for item in _COMPONENTS})

EDGES = (
    TopologyEdge(source="load-balancer", target="api-1", relationship="routes_to"),
    TopologyEdge(source="load-balancer", target="api-2", relationship="routes_to"),
    TopologyEdge(source="api-1", target="redis-1", relationship="uses_cache"),
    TopologyEdge(source="api-2", target="redis-1", relationship="uses_cache"),
    TopologyEdge(source="api-1", target="db-1", relationship="writes_to"),
    TopologyEdge(source="api-1", target="db-2", relationship="reads_from"),
    TopologyEdge(source="api-1", target="db-3", relationship="reads_from"),
    TopologyEdge(source="api-2", target="db-1", relationship="writes_to"),
    TopologyEdge(source="api-2", target="db-2", relationship="reads_from"),
    TopologyEdge(source="api-2", target="db-3", relationship="reads_from"),
)
