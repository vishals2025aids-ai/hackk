from datetime import datetime
from functools import partial

from app.ai.tools.base import EmptyToolArguments, ToolRegistry, ToolSpec
from app.ai.tools.components import (
    CompareComponentsArguments,
    ComponentArguments,
    ComponentMetricsArguments,
    compare_components,
    get_component_health,
    get_component_metrics,
)
from app.ai.tools.deployment import DeploymentArguments, get_deployment_info
from app.ai.tools.health import get_service_health
from app.ai.tools.logs import RecentLogsArguments, get_recent_logs
from app.ai.tools.metrics import get_recent_metrics
from app.ai.tools.runbooks import search_runbooks
from app.ai.tools.topology import get_topology
from app.ai.tools.trace import RequestTraceArguments, get_request_trace
from app.core.config import settings
from app.rag.retriever import RunbookRetriever, build_runbook_retriever
from app.rag.schemas import SearchRunbooksArguments


def build_tool_registry(
    *,
    rag_retriever: RunbookRetriever | None = None,
    rag_enabled: bool | None = None,
    telemetry_started_at: datetime | None = None,
) -> ToolRegistry:
    specs = [
        ToolSpec(
            name="get_topology",
            description=(
                "Return the seven-component architecture and directed dependencies. "
                "It contains no status or incident-control state."
            ),
            arguments_model=EmptyToolArguments,
            handler=get_topology,
        ),
        ToolSpec(
            name="get_component_health",
            description=(
                "Return one component's observed availability, health status, and bounded "
                "error summary without developer failure configuration."
            ),
            arguments_model=ComponentArguments,
            handler=get_component_health,
        ),
        ToolSpec(
            name="get_component_metrics",
            description=(
                "Return a compact type-specific metric summary for one allow-listed component "
                "over an allow-listed time window."
            ),
            arguments_model=ComponentMetricsArguments,
            handler=get_component_metrics,
        ),
        ToolSpec(
            name="compare_components",
            description=(
                "Compare selected metrics for 2 to 7 allow-listed components (e.g. "
                "component_ids=['db-1', 'db-2', 'db-3'] or ['api-1', 'api-2']). "
                "If 1 component_id is passed, returns that component's metrics without comparison."
            ),
            arguments_model=CompareComponentsArguments,
            handler=compare_components,
        ),
        ToolSpec(
            name="get_service_health",
            description=(
                "Return current API, PostgreSQL, and Redis health. It never returns "
                "incident-control state."
            ),
            arguments_model=EmptyToolArguments,
            handler=get_service_health,
        ),
        ToolSpec(
            name="get_recent_metrics",
            description=(
                "Return a bounded recent summary of HTTP, database, Redis, CPU, "
                "and memory metrics. The normal window is five minutes; local "
                "evaluation can narrow it to the scenario boundary."
            ),
            arguments_model=EmptyToolArguments,
            handler=partial(
                get_recent_metrics,
                window_started_at=telemetry_started_at,
            ),
        ),
        ToolSpec(
            name="get_recent_logs",
            description=(
                "Return up to 50 recent structured operational log events with "
                "optional component, request, event, level, and time-window filters. "
                "Internal incident-control events are excluded."
            ),
            arguments_model=RecentLogsArguments,
            handler=partial(get_recent_logs, since=telemetry_started_at),
        ),
        ToolSpec(
            name="get_request_trace",
            description=(
                "Return the bounded observable API, database, and Redis event path for one "
                "validated request ID. Hidden simulation state is excluded."
            ),
            arguments_model=RequestTraceArguments,
            handler=get_request_trace,
        ),
        ToolSpec(
            name="get_deployment_info",
            description=(
                "Return read-only deployment or implementation metadata for one allow-listed "
                "component."
            ),
            arguments_model=DeploymentArguments,
            handler=get_deployment_info,
        ),
    ]
    if settings.rag_enabled if rag_enabled is None else rag_enabled:
        retriever = rag_retriever or build_runbook_retriever()
        specs.append(
            ToolSpec(
                name="search_runbooks",
                description=(
                    "Search only approved operational runbooks and guides by semantic "
                    "similarity. Results are guidance, not proof of a runtime root cause."
                ),
                arguments_model=SearchRunbooksArguments,
                handler=partial(search_runbooks, retriever=retriever),
            )
        )
    return ToolRegistry(specs)
