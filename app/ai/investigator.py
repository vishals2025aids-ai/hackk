import json
import logging
from time import perf_counter
from typing import Any, cast
from uuid import uuid4

from pydantic import ValidationError

from app.ai.client import LLMClient
from app.ai.prompts import SYSTEM_PROMPT
from app.ai.schemas import (
    HumanApprovalPackage,
    InvestigationRequest,
    InvestigationResponse,
    InvestigationStats,
    RunbookReference,
    ToolName,
)
from app.ai.tools.base import (
    InvalidToolArgumentsError,
    ToolExecutionError,
    ToolRegistry,
    UnknownToolError,
)
from app.ai.tools.registry import build_tool_registry
from app.observability.logging import log_event
from app.observability.metrics import (
    AI_DIAGNOSES_TOTAL,
    AI_DIAGNOSIS_CONFIDENCE,
    AI_INPUT_TOKENS_TOTAL,
    AI_INVESTIGATION_DURATION_SECONDS,
    AI_INVESTIGATION_ERRORS_TOTAL,
    AI_INVESTIGATIONS_TOTAL,
    AI_OUTPUT_TOKENS_TOTAL,
    AI_TOOL_CALLS_TOTAL,
)


class InvestigationError(Exception):
    pass


class MaximumInvestigationRoundsError(InvestigationError):
    pass


class InvalidToolRequestError(InvestigationError):
    pass


class MalformedDiagnosisError(InvestigationError):
    pass


class Investigator:
    def __init__(
        self,
        llm_client: LLMClient,
        *,
        tool_registry: ToolRegistry | None = None,
        max_rounds: int = 8,
    ) -> None:
        self._llm_client = llm_client
        self._tool_registry = tool_registry or build_tool_registry()
        self._max_rounds = max_rounds

    def investigate(self, request: InvestigationRequest) -> InvestigationResponse:
        investigation_id = str(uuid4())
        started_at = perf_counter()
        tools_used: list[ToolName] = []
        tool_call_count = 0
        tool_calls_by_name: dict[str, int] = {}
        tool_sequence: list[str] = []
        input_tokens = 0
        output_tokens = 0
        input_tokens_available = False
        output_tokens_available = False
        retrieved_runbooks: list[RunbookReference] = []
        seen_tool_calls: set[tuple[str, str]] = set()
        AI_INVESTIGATIONS_TOTAL.inc()
        log_event(
            logging.INFO,
            "ai_investigation_started",
            investigation_id=investigation_id,
            model=self._llm_client.model_name,
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": request.incident},
        ]

        try:
            for round_number in range(1, self._max_rounds + 1):
                log_event(
                    logging.INFO,
                    "ai_investigation_round_started",
                    investigation_id=investigation_id,
                    round_number=round_number,
                    max_rounds=self._max_rounds,
                )
                response = self._llm_client.complete(
                    messages,
                    self._tool_registry.definitions,
                )
                if response.input_tokens is not None:
                    input_tokens += response.input_tokens
                    input_tokens_available = True
                    AI_INPUT_TOKENS_TOTAL.inc(response.input_tokens)
                if response.output_tokens is not None:
                    output_tokens += response.output_tokens
                    output_tokens_available = True
                    AI_OUTPUT_TOKENS_TOTAL.inc(response.output_tokens)
                if response.input_tokens is not None or response.output_tokens is not None:
                    log_event(
                        logging.INFO,
                        "ai_investigation_round_tokens",
                        investigation_id=investigation_id,
                        round_number=round_number,
                        input_tokens=response.input_tokens,
                        output_tokens=response.output_tokens,
                    )

                if response.tool_calls:
                    log_event(
                        logging.INFO,
                        "ai_investigation_round_decision",
                        investigation_id=investigation_id,
                        round_number=round_number,
                        decision="execute_tools",
                        requested_tools=[tc.name for tc in response.tool_calls],
                    )
                    if round_number >= self._max_rounds:
                        log_event(
                            logging.INFO,
                            "ai_investigation_round_decision",
                            investigation_id=investigation_id,
                            round_number=round_number,
                            decision="force_final_diagnosis_no_tools",
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "You have reached the maximum number of tool rounds. "
                                    "Using only the telemetry and evidence already collected, "
                                    "return your final JSON diagnosis now."
                                ),
                            }
                        )
                        response = self._llm_client.complete(messages, [])
                        if response.tool_calls:
                            raise MaximumInvestigationRoundsError(
                                "The investigation exceeded its bounded tool rounds"
                            )
                    else:
                        messages.append(response.assistant_message)
                    for tool_call in response.tool_calls:
                        tool_call_count += 1
                        tool_sequence.append(tool_call.name)
                        tool_calls_by_name[tool_call.name] = (
                            tool_calls_by_name.get(tool_call.name, 0) + 1
                        )
                        tool_started_at = perf_counter()
                        metric_name = (
                            tool_call.name
                            if tool_call.name in self._tool_registry.names
                            else "invalid"
                        )
                        AI_TOOL_CALLS_TOTAL.labels(tool_name=metric_name).inc()
                        log_event(
                            logging.INFO,
                            "ai_tool_called",
                            investigation_id=investigation_id,
                            tool_name=tool_call.name,
                        )
                        try:
                            raw_arguments = tool_call.arguments_json.strip()
                            arguments = (
                                {} if raw_arguments in {"", "null"} else json.loads(raw_arguments)
                            )
                            if not isinstance(arguments, dict):
                                raise ValueError("Tool arguments must be a JSON object")
                            canonical_args = json.dumps(
                                arguments, sort_keys=True, separators=(",", ":")
                            )
                            call_key = (tool_call.name, canonical_args)
                            if call_key in seen_tool_calls:
                                result = {
                                    "status": "duplicate_skipped",
                                    "message": (
                                        "This exact tool call with identical arguments was already "
                                        "executed. Use the previous result and produce your final "
                                        "JSON diagnosis."
                                    ),
                                }
                                tool_succeeded = True
                            else:
                                seen_tool_calls.add(call_key)
                                result = self._tool_registry.execute(tool_call.name, arguments)
                                if tool_call.name == "search_runbooks":
                                    self._record_retrieved_runbooks(result, retrieved_runbooks)
                                if tool_call.name not in tools_used:
                                    tools_used.append(cast(ToolName, tool_call.name))
                                tool_succeeded = True
                        except (json.JSONDecodeError, ValueError) as exc:
                            raise InvalidToolRequestError(
                                f"Invalid JSON arguments for tool: {tool_call.name}"
                            ) from exc
                        except UnknownToolError as exc:
                            raise InvalidToolRequestError(str(exc)) from exc
                        except InvalidToolArgumentsError as exc:
                            if tool_call.name not in tools_used:
                                tools_used.append(cast(ToolName, tool_call.name))
                            result = {
                                "error": "invalid_tool_arguments",
                                "message": str(exc),
                            }
                            tool_succeeded = False
                        except ToolExecutionError as exc:
                            if tool_call.name not in tools_used:
                                tools_used.append(cast(ToolName, tool_call.name))
                            result = {
                                "error": "tool_temporarily_unavailable",
                                "error_type": type(exc).__name__,
                            }
                            tool_succeeded = False
                        except Exception as exc:
                            if (
                                tool_call.name in self._tool_registry.names
                                and tool_call.name not in tools_used
                            ):
                                tools_used.append(cast(ToolName, tool_call.name))
                            result = {
                                "error": "tool_execution_failed",
                                "error_type": type(exc).__name__,
                            }
                            tool_succeeded = False

                        duration_ms = round((perf_counter() - tool_started_at) * 1000, 3)
                        log_event(
                            logging.INFO if tool_succeeded else logging.ERROR,
                            "ai_tool_completed" if tool_succeeded else "ai_tool_failed",
                            investigation_id=investigation_id,
                            tool_name=tool_call.name,
                            duration_ms=duration_ms,
                        )
                        serialized_result = json.dumps(result, default=str, separators=(",", ":"))
                        if len(serialized_result) > 1800:
                            serialized_result = serialized_result[:1800] + "...[truncated]"
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "name": tool_call.name,
                                "content": serialized_result,
                            }
                        )
                    if response.tool_calls:
                        continue

                guidance_only_tools = {
                    "search_runbooks",
                    "get_topology",
                    "get_deployment_info",
                }
                if not any(tool_name not in guidance_only_tools for tool_name in tools_used):
                    if round_number >= self._max_rounds:
                        raise MaximumInvestigationRoundsError(
                            "The model did not inspect telemetry within the bounded rounds"
                        )
                    messages.append(response.assistant_message)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Inspect runtime telemetry with at least one observability "
                                "tool before returning a diagnosis. A runbook alone is not "
                                "runtime evidence."
                            ),
                        }
                    )
                    if response.tool_calls:
                        continue

                try:
                    diagnosis = self._parse_diagnosis(
                        response.content,
                        tools_used,
                        retrieved_runbooks,
                    )
                except MalformedDiagnosisError:
                    if round_number >= self._max_rounds:
                        raise
                    messages.append(response.assistant_message)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Your final response did not match the required diagnosis "
                                "schema. Return only a corrected JSON object using the exact "
                                "allowed component, component type, failure type, evidence "
                                "source, and field names from the system instructions. Preserve "
                                "the observable conclusion; do not call more tools unless "
                                "correction is impossible from existing evidence."
                            ),
                        }
                    )
                    if response.tool_calls:
                        continue
                duration_ms = round((perf_counter() - started_at) * 1000, 3)
                impacted = ", ".join(diagnosis.impacted_components) or "downstream services"
                approval_package = HumanApprovalPackage(
                    incident_id=investigation_id,
                    root_cause=diagnosis.root_cause,
                    failure_type=diagnosis.failure_type,
                    affected_component=diagnosis.affected_component,
                    confidence=diagnosis.confidence,
                    evidence=diagnosis.evidence,
                    impacted_components=diagnosis.impacted_components,
                    recommended_actions=diagnosis.recommended_actions,
                    risks=[
                        f"Applying changes to {diagnosis.affected_component} may cause brief service interruption.",
                        f"Unverified remediation could prolong {diagnosis.failure_type.value} on {impacted}.",
                    ],
                    potential_impact=(
                        f"Remediation targets {diagnosis.affected_component} ({diagnosis.failure_type.value}); "
                        f"downstream impact affects {impacted}."
                    ),
                    validation_steps=[
                        f"Verify {diagnosis.affected_component} health and latency metrics stabilize after action.",
                        f"Confirm {impacted} error rates and response times return to baseline.",
                    ],
                    rollback_plan=[
                        f"Revert any configuration or traffic-routing changes applied to {diagnosis.affected_component}.",
                        "Restore previous healthy state and re-run read-only health/metrics checks.",
                    ],
                    requires_human_approval=True,
                    approval_status="pending",
                )
                diagnosis = diagnosis.model_copy(
                    update={
                        "investigation_stats": InvestigationStats(
                            investigation_id=investigation_id,
                            duration_ms=duration_ms,
                            tool_call_count=tool_call_count,
                            tool_calls_by_name=tool_calls_by_name,
                            tool_sequence=tool_sequence,
                            input_tokens=input_tokens if input_tokens_available else None,
                            output_tokens=output_tokens if output_tokens_available else None,
                        ),
                        "approval_package": approval_package,
                    }
                )
                log_event(
                    logging.INFO,
                    "ai_investigation_completed",
                    investigation_id=investigation_id,
                    model=self._llm_client.model_name,
                    root_cause=diagnosis.root_cause.value,
                    affected_component=diagnosis.affected_component,
                    failure_type=diagnosis.failure_type.value,
                    impacted_components=diagnosis.impacted_components,
                    confidence=diagnosis.confidence,
                    duration_ms=duration_ms,
                )
                metric_labels = {
                    "affected_component": diagnosis.affected_component,
                    "failure_type": diagnosis.failure_type.value,
                    "model": self._llm_client.model_name,
                }
                AI_DIAGNOSES_TOTAL.labels(**metric_labels).inc()
                AI_DIAGNOSIS_CONFIDENCE.labels(**metric_labels).observe(diagnosis.confidence)
                return diagnosis

            raise MaximumInvestigationRoundsError("The investigation exceeded its bounded rounds")
        except Exception as exc:
            AI_INVESTIGATION_ERRORS_TOTAL.inc()
            log_event(
                logging.ERROR,
                "ai_investigation_failed",
                investigation_id=investigation_id,
                model=self._llm_client.model_name,
                duration_ms=round((perf_counter() - started_at) * 1000, 3),
                exception_type=type(exc).__name__,
                error_message=str(exc),
            )
            raise
        finally:
            AI_INVESTIGATION_DURATION_SECONDS.observe(perf_counter() - started_at)

    @staticmethod
    def _parse_diagnosis(
        content: str | None,
        tools_used: list[ToolName],
        retrieved_runbooks: list[RunbookReference],
    ) -> InvestigationResponse:
        if not content:
            raise MalformedDiagnosisError("The model returned no final diagnosis")
        try:
            cleaned = content.strip()
            if cleaned.startswith("```"):
                lines = cleaned.splitlines()
                if lines and lines[0].startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].strip() == "```":
                    lines = lines[:-1]
                cleaned = "\n".join(lines).strip()
            payload = json.loads(cleaned)
            if not isinstance(payload, dict):
                raise ValueError("Diagnosis must be a JSON object")
            # The application, not the model, is authoritative about executed tools.
            payload["tools_used"] = tools_used
            # The application derives the legacy evaluation label from component/failure.
            payload.pop("root_cause", None)
            available = {(reference.title, reference.source) for reference in retrieved_runbooks}
            selected: list[dict[str, str]] = []
            candidates = payload.get("runbook_references", [])
            if not isinstance(candidates, list):
                candidates = []
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                reference = (candidate.get("title"), candidate.get("source"))
                if reference in available and candidate not in selected:
                    selected.append({"title": str(reference[0]), "source": str(reference[1])})
            payload["runbook_references"] = selected
            source_aliases = {
                "component_health": "health",
                "service_health": "health",
                "component_metrics": "metrics",
                "recent_metrics": "metrics",
                "prometheus": "metrics",
                "recent_logs": "logs",
                "request_trace": "trace",
            }
            for item in payload.get("evidence", []):
                if isinstance(item, dict) and isinstance(item.get("source"), str):
                    item["source"] = source_aliases.get(item["source"], item["source"])
            return InvestigationResponse.model_validate(payload)
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            log_event(
                logging.WARNING,
                "ai_diagnosis_parse_failed",
                error_type=type(exc).__name__,
                error_detail=str(exc)[:500],
                raw_preview=content[:300],
            )
            raise MalformedDiagnosisError(
                "The model returned a diagnosis that did not match the required schema"
            ) from exc

    @staticmethod
    def _record_retrieved_runbooks(
        result: dict[str, Any],
        references: list[RunbookReference],
    ) -> None:
        known = {(reference.title, reference.source) for reference in references}
        for item in result.get("results", []):
            if not isinstance(item, dict):
                continue
            title = item.get("title")
            source = item.get("source")
            if not isinstance(title, str) or not isinstance(source, str):
                continue
            key = (title, source)
            if key in known or len(references) >= 10:
                continue
            try:
                references.append(RunbookReference(title=title, source=source))
                known.add(key)
            except ValidationError:
                continue
