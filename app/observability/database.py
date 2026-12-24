import logging
from time import perf_counter, sleep
from typing import Any

from sqlalchemy import Engine, event
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.incidents.manager import incident_manager
from app.incidents.models import FailureType
from app.observability.logging import log_event
from app.observability.metrics import (
    DB_POOL_CHECKED_OUT,
    DB_POOL_OVERFLOW,
    DB_POOL_SIZE,
    DB_QUERIES_TOTAL,
    DB_QUERY_DURATION_SECONDS,
    DB_QUERY_ERRORS_TOTAL,
)

_TIMING_STACK_KEY = "incident_query_timing_stack"
_KNOWN_OPERATIONS = {"SELECT", "INSERT", "UPDATE", "DELETE"}


def _operation_name(statement: str) -> str:
    first_word = statement.lstrip().partition(" ")[0].upper()
    return first_word if first_word in _KNOWN_OPERATIONS else "OTHER"


def _safe_pool_value(engine: Engine, method_name: str) -> float:
    method = getattr(engine.pool, method_name, None)
    return float(method()) if callable(method) else 0.0


def instrument_database(engine: Engine, database_node: str | None = None) -> None:
    node_id = database_node or settings.write_database_node_id
    metric_labels = {
        "component_id": settings.component_id,
        "database_node": node_id,
    }

    @event.listens_for(engine, "before_cursor_execute")
    def before_cursor_execute(
        conn: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        operation = _operation_name(statement)
        conn.info.setdefault(_TIMING_STACK_KEY, []).append((perf_counter(), operation))
        DB_QUERIES_TOTAL.labels(operation=operation, **metric_labels).inc()
        log_event(
            logging.INFO,
            "db_query_started",
            db_operation=operation,
            database_node=node_id,
        )
        failure = incident_manager.active_failure(node_id)
        if failure == FailureType.HIGH_LATENCY:
            incident_manager.record_injection(
                node_id,
                failure,
                db_operation=operation,
            )
            sleep(settings.database_failure_delay_seconds)
            log_event(
                logging.WARNING,
                "database_query_slow",
                db_operation=operation,
                database_node=node_id,
                duration_ms=round(settings.database_failure_delay_seconds * 1000, 3),
            )
        elif failure == FailureType.CONNECTION_FAILURE:
            stack = conn.info.get(_TIMING_STACK_KEY, [])
            started_at, _ = stack.pop() if stack else (perf_counter(), operation)
            duration_seconds = perf_counter() - started_at
            DB_QUERY_DURATION_SECONDS.labels(operation=operation, **metric_labels).observe(
                duration_seconds
            )
            DB_QUERY_ERRORS_TOTAL.labels(operation=operation, **metric_labels).inc()
            incident_manager.record_injection(
                node_id,
                failure,
                db_operation=operation,
            )
            log_event(
                logging.ERROR,
                "database_query_failed",
                db_operation=operation,
                database_node=node_id,
                duration_ms=round(duration_seconds * 1000, 3),
                exception_type="OperationalError",
            )
            raise OperationalError(
                statement,
                _parameters,
                ConnectionError(f"Database node {node_id} is unavailable"),
            )

    @event.listens_for(engine, "after_cursor_execute")
    def after_cursor_execute(
        conn: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        stack = conn.info.get(_TIMING_STACK_KEY, [])
        started_at, operation = (
            stack.pop() if stack else (perf_counter(), _operation_name(statement))
        )
        duration_seconds = perf_counter() - started_at
        DB_QUERY_DURATION_SECONDS.labels(operation=operation, **metric_labels).observe(
            duration_seconds
        )
        log_event(
            logging.INFO,
            "db_query_completed",
            db_operation=operation,
            database_node=node_id,
            query_duration_ms=round(duration_seconds * 1000, 3),
        )

    @event.listens_for(engine, "handle_error")
    def handle_error(exception_context: Any) -> None:
        connection = exception_context.connection
        stack = connection.info.get(_TIMING_STACK_KEY, []) if connection else []
        started_at, operation = stack.pop() if stack else (perf_counter(), "OTHER")
        duration_seconds = perf_counter() - started_at
        DB_QUERY_DURATION_SECONDS.labels(operation=operation, **metric_labels).observe(
            duration_seconds
        )
        DB_QUERY_ERRORS_TOTAL.labels(operation=operation, **metric_labels).inc()
        error = exception_context.original_exception
        log_event(
            logging.ERROR,
            "db_query_failed",
            db_operation=operation,
            database_node=node_id,
            query_duration_ms=round(duration_seconds * 1000, 3),
            exception_type=type(error).__name__,
            error_message=str(error),
        )

    DB_POOL_SIZE.labels(**metric_labels).set_function(lambda: _safe_pool_value(engine, "size"))
    DB_POOL_CHECKED_OUT.labels(**metric_labels).set_function(
        lambda: _safe_pool_value(engine, "checkedout")
    )
    DB_POOL_OVERFLOW.labels(**metric_labels).set_function(
        lambda: max(0.0, _safe_pool_value(engine, "overflow"))
    )
