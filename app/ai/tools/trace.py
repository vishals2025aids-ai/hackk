from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai.tools.logs import _is_ai_visible
from app.observability.logging import recent_log_store


class RequestTraceArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9-]+$")


def _component_for_event(event: dict[str, Any]) -> str | None:
    if event.get("database_node"):
        return str(event["database_node"])
    if event.get("redis_node"):
        return str(event["redis_node"])
    component = event.get("component_id")
    return str(component) if component else None


def get_request_trace(arguments: BaseModel) -> dict[str, Any]:
    filters = RequestTraceArguments.model_validate(arguments.model_dump())
    relevant_messages = {
        "request_completed",
        "request_failed",
        "db_query_completed",
        "database_query_failed",
        "db_query_failed",
        "redis_operation_completed",
        "redis_operation_failed",
    }
    entries: list[dict[str, Any]] = []
    endpoint: str | None = None
    for event in recent_log_store.snapshot():
        if event.get("request_id") != filters.request_id or not _is_ai_visible(event):
            continue
        if event.get("message") not in relevant_messages:
            continue
        component = _component_for_event(event)
        if component is None:
            continue
        duration = event.get("duration_ms", event.get("query_duration_ms"))
        entry = {
            "timestamp": event.get("timestamp"),
            "component_id": component,
            "event_type": event.get("message"),
            "duration_ms": duration,
        }
        if event.get("status_code") is not None:
            entry["status_code"] = event["status_code"]
        entries.append(entry)
        if event.get("endpoint"):
            endpoint = str(event["endpoint"])
    entries.sort(key=lambda item: str(item.get("timestamp", "")))
    return {
        "request_id": filters.request_id,
        "endpoint": endpoint,
        "path": entries[:50],
        "complete": any(
            item["event_type"] in {"request_completed", "request_failed"} for item in entries
        ),
    }
