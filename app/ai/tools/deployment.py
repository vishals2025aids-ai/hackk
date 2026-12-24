from typing import Any

from pydantic import BaseModel, ConfigDict

from app.ai.schemas import ComponentId
from app.core.config import settings
from app.topology.definitions import COMPONENTS


class DeploymentArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_id: ComponentId


def get_deployment_info(arguments: BaseModel) -> dict[str, Any]:
    filters = DeploymentArguments.model_validate(arguments.model_dump())
    component = COMPONENTS[filters.component_id]
    result: dict[str, Any] = {
        "component_id": component.component_id,
        "component_type": component.component_type,
        "environment": settings.environment,
        "metadata": component.metadata,
    }
    if component.component_type == "api":
        result.update(
            {
                "app_version": settings.app_version,
                "deployment_id": settings.deployment_id,
                "git_commit": settings.git_commit,
                "instance_id": component.component_id,
            }
        )
    elif component.component_type == "database":
        result["implementation"] = "PostgreSQL with pgvector"
    elif component.component_type == "cache":
        result["implementation"] = "Redis"
    else:
        result["implementation"] = "Nginx"
    return result
