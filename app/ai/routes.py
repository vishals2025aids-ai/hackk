from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.ai.client import (
    LLMProviderError,
    LLMTimeoutError,
    MissingLLMConfigurationError,
)
from app.ai.investigator import (
    InvestigationError,
    Investigator,
)
from app.ai.providers.factory import build_llm_client
from app.ai.schemas import InvestigationRequest, InvestigationResponse
from app.ai.tools.registry import build_tool_registry
from app.core.config import settings

ai_router = APIRouter(prefix="/ai", tags=["AI investigation"])


def _evaluation_overrides(request: Request) -> tuple[bool | None, datetime | None]:
    rag_header = request.headers.get("x-evaluation-rag-enabled")
    start_header = request.headers.get("x-evaluation-window-start")
    if rag_header is None and start_header is None:
        return None, None
    if settings.environment.lower() != "local":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Evaluation overrides are available only when ENVIRONMENT=local",
        )

    rag_enabled: bool | None = None
    if rag_header is not None:
        normalized = rag_header.strip().lower()
        if normalized not in {"true", "false"}:
            raise HTTPException(status_code=400, detail="Invalid evaluation RAG mode")
        rag_enabled = normalized == "true"

    started_at: datetime | None = None
    if start_header is not None:
        try:
            started_at = datetime.fromisoformat(start_header.replace("Z", "+00:00"))
            if started_at.tzinfo is None:
                raise ValueError("timezone required")
            started_at = started_at.astimezone(UTC)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid evaluation telemetry start time",
            ) from exc
        age_seconds = (datetime.now(UTC) - started_at).total_seconds()
        if age_seconds < -5 or age_seconds > 300:
            raise HTTPException(
                status_code=400,
                detail="Evaluation telemetry start time is outside the allowed window",
            )
    return rag_enabled, started_at


def get_investigator(request: Request) -> Investigator:
    try:
        client = build_llm_client()
    except MissingLLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    rag_enabled, telemetry_started_at = _evaluation_overrides(request)
    return Investigator(
        client,
        tool_registry=build_tool_registry(
            rag_enabled=rag_enabled,
            telemetry_started_at=telemetry_started_at,
        ),
        max_rounds=settings.max_investigation_rounds,
    )


@ai_router.post("/investigate", response_model=InvestigationResponse)
def investigate(
    request: InvestigationRequest,
    investigator: Investigator = Depends(get_investigator),
) -> InvestigationResponse:
    try:
        return investigator.investigate(request)
    except LLMTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="The LLM provider timed out",
        ) from exc
    except (LLMProviderError, InvestigationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
