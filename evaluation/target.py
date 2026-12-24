import re
from datetime import datetime

import httpx

from app.ai.schemas import InvestigationResponse
from evaluation.errors import EvaluationInvestigationError
from evaluation.models import EvaluationScenario, IncidentConfiguration


class EvaluationTargetError(RuntimeError):
    pass


class HttpEvaluationTarget:
    """Exercises the real Nginx boundary while keeping labels outside AI requests."""

    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
        )

    def close(self) -> None:
        self._client.close()

    def reset(self) -> None:
        response = self._client.post("/internal/evaluation/reset")
        response.raise_for_status()

    def verify_healthy(self) -> None:
        incidents = self._client.get("/internal/incidents")
        incidents.raise_for_status()
        active = [state for state in incidents.json() if state.get("enabled")]
        if active:
            raise EvaluationTargetError("One or more injected failures remain active")

        liveness = self._client.get("/live")
        liveness.raise_for_status()
        component_health = self._client.get("/components/health")
        component_health.raise_for_status()
        payload = component_health.json()
        if payload.get("status") != "healthy":
            unhealthy = sorted(
                component
                for component, state in payload.get("components", {}).items()
                if state != "healthy"
            )
            raise EvaluationTargetError(
                "Components did not recover: " + ", ".join(unhealthy or ["unknown"])
            )

    def warm_up(self) -> None:
        response = self._client.post(
            "/internal/traffic",
            json={"traffic_type": "mixed", "request_count": 6, "concurrency": 2},
        )
        response.raise_for_status()
        if response.json().get("completed") != 6:
            raise EvaluationTargetError("Healthy warm-up traffic did not complete")

    def enable_incident(self, incident: IncidentConfiguration) -> None:
        response = self._client.post(
            "/internal/incidents/enable",
            json=incident.model_dump(mode="json"),
        )
        response.raise_for_status()

    def disable_incident(self, incident: IncidentConfiguration) -> None:
        response = self._client.post(
            "/internal/incidents/disable",
            json={"component_id": incident.component_id},
        )
        response.raise_for_status()

    def generate_traffic(self, scenario: EvaluationScenario) -> None:
        # Only workload shape crosses this boundary; labels and expected signals do not.
        traffic = scenario.traffic
        response = self._client.post(
            "/internal/traffic",
            json={
                "traffic_type": traffic.type,
                "request_count": traffic.requests,
                "concurrency": traffic.concurrency,
            },
        )
        response.raise_for_status()

    def investigate(
        self,
        alert: str,
        *,
        investigation_id: str,
        rag_enabled: bool,
        telemetry_started_at: datetime,
    ) -> InvestigationResponse:
        # The AI-facing body deliberately contains the alert and nothing else.
        response = self._client.post(
            "/ai/investigate",
            json={"incident": alert},
            headers={
                "X-Request-ID": investigation_id,
                "X-Evaluation-RAG-Enabled": str(rag_enabled).lower(),
                "X-Evaluation-Window-Start": telemetry_started_at.isoformat(),
            },
        )
        if response.is_error:
            try:
                detail = str(response.json().get("detail", "Investigation request failed"))
            except (ValueError, TypeError, AttributeError):
                detail = "Investigation request failed"
            match = re.search(r"HTTP\s+(\d{3})", detail)
            provider_status = int(match.group(1)) if match else None
            raise EvaluationInvestigationError(
                f"Backend returned HTTP {response.status_code}: {detail}",
                gateway_status_code=response.status_code,
                provider_status_code=provider_status,
            )
        return InvestigationResponse.model_validate(response.json())
