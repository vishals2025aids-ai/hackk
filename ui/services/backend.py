from typing import Literal

import httpx
from pydantic import TypeAdapter, ValidationError

from ui.models import (
    ComponentDetail,
    ComponentId,
    DeploymentInfo,
    HealthStatus,
    IncidentState,
    InvestigationResult,
    MetricsSummary,
    MetricsTimeSeries,
    TopologyResponse,
    TrafficResult,
)

IncidentName = Literal["slow_database", "redis_failure", "cpu_saturation"]
FailureName = Literal[
    "high_latency",
    "connection_failure",
    "cpu_saturation",
    "backend_failure",
]
TrafficKind = Literal["orders", "products", "mixed", "cpu"]


class BackendError(RuntimeError):
    pass


class BackendUnavailableError(BackendError):
    pass


class MalformedBackendResponseError(BackendError):
    pass


class BackendClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        *,
        investigation_timeout_seconds: float | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._investigation_timeout_seconds = investigation_timeout_seconds or timeout_seconds
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def health(self) -> HealthStatus:
        return self._validated("GET", "/health", HealthStatus, accepted_statuses={503})

    def deployment(self) -> DeploymentInfo:
        return self._validated("GET", "/deployment", DeploymentInfo)

    def get_topology(self) -> TopologyResponse:
        return self._validated("GET", "/topology", TopologyResponse)

    def get_component(self, component_id: ComponentId) -> ComponentDetail:
        return self._validated(
            "GET",
            f"/components/{component_id}",
            ComponentDetail,
        )

    def get_system_health(self) -> dict[ComponentId, str]:
        return {node.component_id: node.status for node in self.get_topology().nodes}

    def metrics_summary(self) -> MetricsSummary:
        return self._validated("GET", "/observability/summary", MetricsSummary)

    def metrics_timeseries(self, minutes: int = 15) -> MetricsTimeSeries:
        return self._validated(
            "GET",
            "/observability/timeseries",
            MetricsTimeSeries,
            params={"minutes": minutes},
        )

    def incidents(self) -> list[IncidentState]:
        payload = self._request("GET", "/internal/incidents")
        try:
            return [IncidentState.model_validate(item) for item in payload]
        except (ValidationError, TypeError) as exc:
            raise MalformedBackendResponseError(
                "The backend returned malformed incident state"
            ) from exc

    def supported_failures(self) -> dict[ComponentId, list[FailureName]]:
        payload = self._request("GET", "/internal/incidents/supported")
        try:
            return TypeAdapter(dict[ComponentId, list[FailureName]]).validate_python(payload)
        except ValidationError as exc:
            raise MalformedBackendResponseError(
                "The backend returned a malformed failure catalog"
            ) from exc

    def enable_component_failure(
        self,
        component_id: ComponentId,
        failure_type: FailureName,
    ) -> IncidentState:
        return self._validated(
            "POST",
            "/internal/incidents/enable",
            IncidentState,
            json={"component_id": component_id, "failure_type": failure_type},
        )

    def clear_component_failure(self, component_id: ComponentId) -> IncidentState:
        return self._validated(
            "POST",
            "/internal/incidents/disable",
            IncidentState,
            json={"component_id": component_id},
        )

    def set_incident(self, incident: IncidentName, enabled: bool) -> IncidentState:
        action = "enable" if enabled else "disable"
        return self._validated(
            "POST",
            f"/internal/incidents/{incident}/{action}",
            IncidentState,
        )

    def generate_traffic(
        self,
        kind: TrafficKind,
        requests: int = 20,
        concurrency: int = 3,
    ) -> TrafficResult:
        return self._validated(
            "POST",
            "/internal/traffic",
            TrafficResult,
            json={
                "traffic_type": kind,
                "request_count": requests,
                "concurrency": concurrency,
            },
        )

    def investigate(self, alert: str) -> InvestigationResult:
        return self._validated(
            "POST",
            "/ai/investigate",
            InvestigationResult,
            json={"incident": alert},
            timeout=self._investigation_timeout_seconds,
        )

    def _validated(
        self,
        method: str,
        path: str,
        model,
        *,
        accepted_statuses: set[int] | None = None,
        **kwargs,
    ):
        payload = self._request(
            method,
            path,
            accepted_statuses=accepted_statuses,
            **kwargs,
        )
        try:
            return model.model_validate(payload)
        except ValidationError as exc:
            raise MalformedBackendResponseError(
                "The backend returned an unexpected response"
            ) from exc

    def _request(
        self,
        method: str,
        path: str,
        *,
        accepted_statuses: set[int] | None = None,
        **kwargs,
    ):
        try:
            response = self._client.request(method, path, **kwargs)
            if response.status_code not in (accepted_statuses or set()):
                response.raise_for_status()
            return response.json()
        except httpx.TimeoutException as exc:
            raise BackendUnavailableError("The backend request timed out") from exc
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                detail = str(exc.response.json().get("detail", ""))
            except (ValueError, AttributeError):
                pass
            message = detail[:300] or f"Backend returned HTTP {exc.response.status_code}"
            raise BackendError(message) from exc
        except (httpx.RequestError, ValueError) as exc:
            raise BackendUnavailableError("The backend is unavailable") from exc
