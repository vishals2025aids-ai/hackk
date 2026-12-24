import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import settings
from app.incidents.injectors import run_cpu_workload
from app.incidents.manager import InvalidComponentFailureError, incident_manager
from app.incidents.models import (
    SUPPORTED_FAILURES,
    CpuWorkloadResponse,
    IncidentDisableRequest,
    IncidentEnableRequest,
    IncidentState,
    IncidentType,
    TrafficRequest,
    TrafficResponse,
)
from app.incidents.traffic import generate_traffic
from app.observability.logging import log_event, recent_log_store


def require_local_environment() -> None:
    if settings.environment.lower() != "local":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incident controls are available only when ENVIRONMENT=local",
        )


incident_router = APIRouter(
    prefix="/internal",
    tags=["local incident controls"],
    dependencies=[Depends(require_local_environment)],
)


def _peer_url() -> str | None:
    if settings.instance_id == "api-1":
        return settings.api_2_url
    if settings.instance_id == "api-2":
        return settings.api_1_url
    return None


def _sync_peer(path: str, payload: dict | None = None) -> None:
    peer_url = _peer_url()
    if not peer_url:
        return
    try:
        httpx.post(
            f"{peer_url.rstrip('/')}{path}",
            json=payload,
            timeout=settings.topology_health_timeout_seconds,
        ).raise_for_status()
    except httpx.HTTPError as exc:
        log_event(
            logging.ERROR,
            "incident_sync_failed",
            peer_instance="api-2" if settings.instance_id == "api-1" else "api-1",
            exception_type=type(exc).__name__,
        )


def _invalid_failure(exc: InvalidComponentFailureError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


@incident_router.get("/incidents", response_model=list[IncidentState])
def list_incidents() -> list[IncidentState]:
    return incident_manager.list_states()


@incident_router.get("/incidents/supported")
def supported_incidents() -> dict[str, list[str]]:
    return {
        component_id: [failure.value for failure in failures]
        for component_id, failures in SUPPORTED_FAILURES.items()
    }


@incident_router.post("/incidents/enable", response_model=IncidentState)
def enable_component_incident(request: IncidentEnableRequest) -> IncidentState:
    try:
        result = incident_manager.enable(request.component_id, request.failure_type)
    except InvalidComponentFailureError as exc:
        raise _invalid_failure(exc) from exc
    _sync_peer("/internal/incidents/sync/enable", request.model_dump(mode="json"))
    return result


@incident_router.post("/incidents/disable", response_model=IncidentState)
def disable_component_incident(request: IncidentDisableRequest) -> IncidentState:
    try:
        result = incident_manager.disable(request.component_id)
    except InvalidComponentFailureError as exc:
        raise _invalid_failure(exc) from exc
    _sync_peer("/internal/incidents/sync/disable", request.model_dump(mode="json"))
    return result


@incident_router.post("/incidents/sync/enable", response_model=IncidentState)
def sync_enable_component_incident(request: IncidentEnableRequest) -> IncidentState:
    try:
        return incident_manager.enable(request.component_id, request.failure_type)
    except InvalidComponentFailureError as exc:
        raise _invalid_failure(exc) from exc


@incident_router.post("/incidents/sync/disable", response_model=IncidentState)
def sync_disable_component_incident(request: IncidentDisableRequest) -> IncidentState:
    try:
        return incident_manager.disable(request.component_id)
    except InvalidComponentFailureError as exc:
        raise _invalid_failure(exc) from exc


# Compatibility endpoints keep the unchanged evaluation framework operational.
@incident_router.post("/incidents/{incident_type}/enable", response_model=IncidentState)
def enable_legacy_incident(incident_type: IncidentType) -> IncidentState:
    result = incident_manager.enable(incident_type)
    _sync_peer(
        "/internal/incidents/sync/enable",
        {"component_id": result.component_id, "failure_type": result.failure_type.value},
    )
    return result


@incident_router.post("/incidents/{incident_type}/disable", response_model=IncidentState)
def disable_legacy_incident(incident_type: IncidentType) -> IncidentState:
    result = incident_manager.disable(incident_type)
    _sync_peer("/internal/incidents/sync/disable", {"component_id": result.component_id})
    return result


@incident_router.post("/traffic", response_model=TrafficResponse)
def traffic(request: TrafficRequest) -> TrafficResponse:
    return generate_traffic(request)


@incident_router.get("/workload/cpu", response_model=CpuWorkloadResponse)
def cpu_workload() -> CpuWorkloadResponse:
    iterations, checksum, duration_ms = run_cpu_workload()
    return CpuWorkloadResponse(
        incident_enabled=iterations > 0,
        iterations=iterations,
        checksum=checksum,
        duration_ms=duration_ms,
    )


@incident_router.post("/incidents/sync/reset")
def sync_reset() -> dict[str, str]:
    incident_manager.reset()
    return {"status": "reset"}


@incident_router.post("/evaluation/reset")
def reset_evaluation_state() -> dict[str, str]:
    incident_manager.reset()
    recent_log_store.clear()
    _sync_peer("/internal/incidents/sync/reset")
    return {"status": "reset"}
