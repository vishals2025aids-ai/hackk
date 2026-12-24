import json
import logging
import sys
from collections import deque
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from app.core.config import settings
from app.observability.context import get_request_id

LOGGER_NAME = "incident_app"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(_record_payload(record), default=str, separators=(",", ":"))


def _record_payload(record: logging.LogRecord) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "log_level": record.levelname,
        "message": record.getMessage(),
        "component_id": settings.component_id,
        "instance_id": settings.instance_id,
    }
    payload.update(getattr(record, "event_fields", {}))
    return payload


class RecentLogStore:
    """Bounded in-process copy of application events for the read-only AI tool."""

    def __init__(self, max_events: int = 500) -> None:
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._lock = RLock()

    def append(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._events.append(dict(event))

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(event) for event in self._events]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


recent_log_store = RecentLogStore()


class RecentLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        recent_log_store.append(_record_payload(record))


def configure_logging() -> None:
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not any(getattr(handler, "_incident_json_handler", False) for handler in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        handler._incident_json_handler = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    if not any(getattr(handler, "_recent_log_handler", False) for handler in logger.handlers):
        recent_handler = RecentLogHandler()
        recent_handler._recent_log_handler = True  # type: ignore[attr-defined]
        logger.addHandler(recent_handler)


def log_event(level: int, message: str, **fields: Any) -> None:
    request_id = get_request_id()
    if request_id is not None and "request_id" not in fields:
        fields["request_id"] = request_id
    clean_fields = {key: value for key, value in fields.items() if value is not None}
    logging.getLogger(LOGGER_NAME).log(
        level,
        message,
        extra={"event_fields": clean_fields},
    )
