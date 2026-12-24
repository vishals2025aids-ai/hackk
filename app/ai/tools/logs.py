from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.schemas import ComponentId, TimeWindow
from app.observability.logging import recent_log_store

_HIDDEN_EVENT_TYPES = {
    "api_backend_rejected",
    "api_cpu_workload",
    "api_request_slow",
    "database_query_slow",
    "incident_enabled",
    "incident_disabled",
    "incident_injected",
    "incident_sync_failed",
    "redis_operation_slow",
}

_HIDDEN_FIELDS = {
    "active_incident",
    "enabled",
    "enabled_at",
    "failure_type",
    "incident_type",
    "injected_component",
    "simulation_metadata",
}


class RecentLogsArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None
    component_id: ComponentId | None = None
    endpoint: str | None = Field(default=None, min_length=1, max_length=200)
    request_id: str | None = Field(default=None, min_length=1, max_length=128)
    event_type: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        pattern=r"^[a-zA-Z0-9_]+$",
    )
    limit: int = Field(default=20, ge=1, le=50)
    time_window: TimeWindow = "5m"


def _is_ai_visible(event: dict[str, Any]) -> bool:
    message = event.get("message")
    if (
        message in _HIDDEN_EVENT_TYPES
        or (isinstance(message, str) and message.startswith("incident_"))
        or any(field in event for field in _HIDDEN_FIELDS)
    ):
        return False
    if any(
        isinstance(event.get(field), str) and event[field].startswith("/internal")
        for field in ("path", "endpoint")
    ):
        return False
    return not any(
        isinstance(event.get(field), str) and event[field].startswith("/observability/ai")
        for field in ("path", "endpoint")
    )


def _matches_component(event: dict[str, Any], component_id: str) -> bool:
    return component_id in {
        event.get("component_id"),
        event.get("database_node"),
        event.get("redis_node"),
    }


def _window_start(window: TimeWindow) -> datetime:
    minutes = int(window.removesuffix("m"))
    return datetime.now(UTC) - timedelta(minutes=minutes)


def get_recent_logs(
    arguments: BaseModel,
    *,
    since: datetime | None = None,
) -> dict[str, Any]:
    filters = RecentLogsArguments.model_validate(arguments.model_dump())
    effective_since = _window_start(filters.time_window)
    if since is not None and since > effective_since:
        effective_since = since
    matches: list[dict[str, Any]] = []
    for event in reversed(recent_log_store.snapshot()):
        try:
            event_time = datetime.fromisoformat(str(event.get("timestamp", "")))
        except ValueError:
            continue
        if event_time < effective_since:
            continue
        if not _is_ai_visible(event):
            continue
        if filters.component_id and not _matches_component(event, filters.component_id):
            continue
        if filters.level and event.get("log_level") != filters.level:
            continue
        if filters.endpoint and event.get("endpoint") != filters.endpoint:
            continue
        if filters.request_id and event.get("request_id") != filters.request_id:
            continue
        if filters.event_type and event.get("message") != filters.event_type:
            continue
        matches.append(event)
        if len(matches) >= filters.limit:
            break

    matches.reverse()
    return {
        "events": matches,
        "returned": len(matches),
        "limit": filters.limit,
        "time_window": filters.time_window,
    }
