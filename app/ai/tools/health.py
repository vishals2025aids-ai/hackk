from typing import Any

from pydantic import BaseModel

from app.ai.tools.base import EmptyToolArguments
from app.db.redis import redis_client
from app.db.session import SessionLocal
from app.services.health import check_dependencies


def get_service_health(_: BaseModel | EmptyToolArguments) -> dict[str, Any]:
    with SessionLocal() as db:
        return check_dependencies(db, redis_client).model_dump(mode="json")
