import logging
from asyncio import sleep
from time import perf_counter
from typing import Any
from uuid import uuid4

from starlette.responses import JSONResponse

from app.core.config import settings
from app.incidents.injectors import run_cpu_workload
from app.incidents.manager import incident_manager
from app.incidents.models import FailureType
from app.observability.context import reset_request_id, set_request_id
from app.observability.logging import log_event
from app.observability.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL


class RequestTelemetryMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        supplied_request_id = next(
            (
                value.decode("latin-1").strip()
                for key, value in scope.get("headers", [])
                if key.lower() == b"x-request-id" and value.strip()
            ),
            None,
        )
        request_id = supplied_request_id or str(uuid4())
        token = set_request_id(request_id)
        started_at = perf_counter()
        status_code = 500

        async def send_with_request_id(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                headers.append((b"x-instance-id", settings.instance_id.encode("latin-1")))
                headers.append((b"x-component-id", settings.component_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        try:
            short_circuited = await self._apply_component_effect(
                scope,
                receive,
                send_with_request_id,
            )
            if not short_circuited:
                await self.app(scope, receive, send_with_request_id)
        except Exception as exc:
            duration_seconds = perf_counter() - started_at
            endpoint = self._endpoint(scope)
            self._record_metrics(scope, endpoint, 500, duration_seconds)
            log_event(
                logging.ERROR,
                "request_failed",
                request_id=request_id,
                method=scope["method"],
                path=scope.get("path", ""),
                endpoint=endpoint,
                status_code=500,
                duration_ms=round(duration_seconds * 1000, 3),
                exception_type=type(exc).__name__,
                error_message=str(exc),
            )
            raise
        else:
            duration_seconds = perf_counter() - started_at
            endpoint = self._endpoint(scope)
            self._record_metrics(scope, endpoint, status_code, duration_seconds)
            log_event(
                logging.ERROR if status_code >= 500 else logging.INFO,
                "request_completed",
                request_id=request_id,
                method=scope["method"],
                path=scope.get("path", ""),
                endpoint=endpoint,
                status_code=status_code,
                duration_ms=round(duration_seconds * 1000, 3),
            )
        finally:
            reset_request_id(token)

    @staticmethod
    async def _apply_component_effect(
        scope: dict[str, Any],
        receive: Any,
        send: Any,
    ) -> bool:
        path = scope.get("path", "")
        is_control_path = path.startswith("/internal/incidents") or path.startswith(
            "/internal/evaluation"
        )
        effect_paths = {"/products", "/orders", "/checkout", "/internal/workload/cpu"}
        if not is_control_path and path in effect_paths:
            failure = incident_manager.active_failure(settings.component_id)
            if failure == FailureType.HIGH_LATENCY:
                started_at = perf_counter()
                await sleep(settings.api_failure_delay_seconds)
                log_event(
                    logging.WARNING,
                    "api_request_slow",
                    component_id=settings.component_id,
                    instance_id=settings.instance_id,
                    duration_ms=round((perf_counter() - started_at) * 1000, 3),
                )
            elif failure == FailureType.CPU_SATURATION:
                if path != "/internal/workload/cpu":
                    run_cpu_workload()

        backend_failure = incident_manager.active_failure("load-balancer")
        if (
            backend_failure == FailureType.BACKEND_FAILURE
            and settings.instance_id == "api-1"
            and path in effect_paths
        ):
            scope["telemetry_endpoint_override"] = path
            log_event(
                logging.ERROR,
                "api_backend_rejected",
                component_id=settings.component_id,
                instance_id=settings.instance_id,
                error_type="BackendUnavailable",
            )
            response = JSONResponse(
                {"detail": "Selected backend is temporarily unavailable"},
                status_code=503,
            )
            await response(scope, receive, send)
            return True
        return False

    @staticmethod
    def _endpoint(scope: dict[str, Any]) -> str:
        override = scope.get("telemetry_endpoint_override")
        if override:
            return str(override)
        route = scope.get("route")
        route_path = getattr(route, "path", None)
        return route_path if route_path else "unmatched"

    @staticmethod
    def _record_metrics(
        scope: dict[str, Any],
        endpoint: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        labels = {
            "component_id": settings.component_id,
            "method": scope["method"],
            "endpoint": endpoint,
            "status_code": str(status_code),
        }
        HTTP_REQUESTS_TOTAL.labels(**labels).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(**labels).observe(duration_seconds)
