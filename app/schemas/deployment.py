from pydantic import BaseModel


class DeploymentResponse(BaseModel):
    app_version: str
    deployment_id: str
    git_commit: str
    environment: str
    instance_id: str
    component_id: str
