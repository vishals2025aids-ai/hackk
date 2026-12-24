from typing import Any

from pydantic import BaseModel

from app.topology.definitions import COMPONENTS, EDGES


def get_topology(_: BaseModel) -> dict[str, Any]:
    """Return only static architecture facts; never developer incident state."""
    return {
        "nodes": [
            {
                "component_id": component.component_id,
                "component_type": component.component_type,
                "display_name": component.display_name,
                "metadata": component.metadata,
            }
            for component in COMPONENTS.values()
        ],
        "edges": [edge.model_dump() for edge in EDGES],
    }
