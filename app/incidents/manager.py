import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from app.incidents.models import (
    SUPPORTED_FAILURES,
    FailureType,
    IncidentState,
    IncidentType,
)
from app.observability.logging import log_event
from app.observability.metrics import INCIDENT_ACTIVE, INCIDENT_INJECTIONS_TOTAL

_LEGACY_TARGETS = {
    IncidentType.SLOW_DATABASE: ("db-2", FailureType.HIGH_LATENCY),
    IncidentType.REDIS_FAILURE: ("redis-1", FailureType.CONNECTION_FAILURE),
    IncidentType.CPU_SATURATION: ("api-1", FailureType.CPU_SATURATION),
}


@dataclass
class _MutableIncidentState:
    failure_type: FailureType | None = None
    enabled: bool = False
    enabled_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class InvalidComponentFailureError(ValueError):
    pass


class IncidentManager:
    def __init__(self) -> None:
        self._lock = RLock()
        self._states = {
            component_id: _MutableIncidentState() for component_id in SUPPORTED_FAILURES
        }
        self._legacy_enabled: set[IncidentType] = set()
        self.reset()

    def enable(
        self,
        component_id: str | IncidentType,
        failure_type: FailureType | dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IncidentState:
        legacy_type = component_id if isinstance(component_id, IncidentType) else None
        if legacy_type is not None:
            component_id, mapped_failure = _LEGACY_TARGETS[legacy_type]
            if isinstance(failure_type, dict):
                metadata = failure_type
            failure_type = mapped_failure
        if not isinstance(failure_type, FailureType):
            raise InvalidComponentFailureError("A supported failure_type is required")
        self.validate(str(component_id), failure_type)

        with self._lock:
            state = self._states[str(component_id)]
            changed = not state.enabled or state.failure_type != failure_type
            if changed:
                if state.enabled and state.failure_type is not None:
                    self._set_active_metric(str(component_id), state.failure_type, 0)
                state.failure_type = failure_type
                state.enabled = True
                state.enabled_at = datetime.now(UTC)
                state.metadata = dict(metadata or {})
            if legacy_type is not None:
                self._legacy_enabled.add(legacy_type)
            self._set_active_metric(str(component_id), failure_type, 1)
            result = self._snapshot(str(component_id), state)

        if changed:
            log_event(
                logging.WARNING,
                "incident_enabled",
                component_id=str(component_id),
                failure_type=failure_type.value,
                metadata=result.metadata,
            )
        return result

    def disable(self, component_id: str | IncidentType) -> IncidentState:
        legacy_type = component_id if isinstance(component_id, IncidentType) else None
        if legacy_type is not None:
            component_id, _ = _LEGACY_TARGETS[legacy_type]
        component_id = str(component_id)
        if component_id not in self._states:
            raise InvalidComponentFailureError(f"Unknown component: {component_id}")

        with self._lock:
            state = self._states[component_id]
            changed = state.enabled
            previous_failure = state.failure_type
            if previous_failure is not None:
                self._set_active_metric(component_id, previous_failure, 0)
            state.failure_type = None
            state.enabled = False
            state.enabled_at = None
            state.metadata = {}
            if legacy_type is not None:
                self._legacy_enabled.discard(legacy_type)
            result = self._snapshot(component_id, state)

        if changed:
            log_event(
                logging.WARNING,
                "incident_disabled",
                component_id=component_id,
                failure_type=previous_failure.value if previous_failure else None,
            )
        return result

    def active_failure(self, component_id: str) -> FailureType | None:
        with self._lock:
            state = self._states.get(component_id)
            return state.failure_type if state and state.enabled else None

    def is_enabled(self, incident_type: IncidentType) -> bool:
        with self._lock:
            return incident_type in self._legacy_enabled

    def list_states(self) -> list[IncidentState]:
        with self._lock:
            return [self._snapshot(key, state) for key, state in self._states.items()]

    def record_injection(
        self,
        component_id: str | IncidentType,
        failure_type: FailureType | None = None,
        **metadata: Any,
    ) -> None:
        if isinstance(component_id, IncidentType):
            component_id, mapped_failure = _LEGACY_TARGETS[component_id]
            failure_type = failure_type or mapped_failure
        if failure_type is None:
            return
        INCIDENT_INJECTIONS_TOTAL.labels(
            component_id=str(component_id),
            failure_type=failure_type.value,
        ).inc()
        log_event(
            logging.WARNING,
            "incident_injected",
            component_id=str(component_id),
            failure_type=failure_type.value,
            **metadata,
        )

    def reset(self) -> None:
        with self._lock:
            for component_id, state in self._states.items():
                if state.failure_type is not None:
                    self._set_active_metric(component_id, state.failure_type, 0)
                state.failure_type = None
                state.enabled = False
                state.enabled_at = None
                state.metadata = {}
            self._legacy_enabled.clear()

    @staticmethod
    def validate(component_id: str, failure_type: FailureType) -> None:
        supported = SUPPORTED_FAILURES.get(component_id)
        if supported is None:
            raise InvalidComponentFailureError(f"Unknown component: {component_id}")
        if failure_type not in supported:
            raise InvalidComponentFailureError(
                f"{failure_type.value} is not supported for {component_id}"
            )

    @staticmethod
    def _set_active_metric(
        component_id: str,
        failure_type: FailureType,
        value: int,
    ) -> None:
        INCIDENT_ACTIVE.labels(
            component_id=component_id,
            failure_type=failure_type.value,
        ).set(value)

    @staticmethod
    def _snapshot(component_id: str, state: _MutableIncidentState) -> IncidentState:
        return IncidentState(
            component_id=component_id,
            failure_type=state.failure_type,
            enabled=state.enabled,
            enabled_at=state.enabled_at,
            metadata=dict(state.metadata),
        )


incident_manager = IncidentManager()
