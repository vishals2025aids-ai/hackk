from collections.abc import Callable
from datetime import UTC, datetime
from time import perf_counter, sleep
from typing import Protocol
from uuid import uuid4

from app.ai.schemas import InvestigationResponse
from evaluation.models import (
    EvaluationRun,
    EvaluationScenario,
    IncidentConfiguration,
    ScenarioResult,
)
from evaluation.scoring import impacted_component_scores, score_recommendations


class EvaluationTarget(Protocol):
    def reset(self) -> None: ...
    def verify_healthy(self) -> None: ...
    def warm_up(self) -> None: ...
    def enable_incident(self, incident: IncidentConfiguration) -> None: ...
    def disable_incident(self, incident: IncidentConfiguration) -> None: ...
    def generate_traffic(self, scenario: EvaluationScenario) -> None: ...
    def investigate(
        self,
        alert: str,
        *,
        investigation_id: str,
        rag_enabled: bool,
        telemetry_started_at: datetime,
    ) -> InvestigationResponse: ...


class EvaluationRunner:
    def __init__(
        self,
        target: EvaluationTarget,
        *,
        rag_enabled: bool,
        isolation_wait_seconds: float,
        telemetry_wait_seconds: float,
        recovery_wait_seconds: float = 2.0,
        input_cost_per_million: float | None = None,
        output_cost_per_million: float | None = None,
        sleeper: Callable[[float], None] = sleep,
        progress: Callable[[str], None] = print,
        checkpoint: Callable[[EvaluationRun], None] | None = None,
    ) -> None:
        self._target = target
        self._rag_enabled = rag_enabled
        self._isolation_wait_seconds = isolation_wait_seconds
        self._telemetry_wait_seconds = telemetry_wait_seconds
        self._recovery_wait_seconds = recovery_wait_seconds
        self._input_cost = input_cost_per_million
        self._output_cost = output_cost_per_million
        self._sleep = sleeper
        self._progress = progress
        self._checkpoint = checkpoint

    def run(
        self,
        scenarios: list[EvaluationScenario],
        *,
        run_id: str | None = None,
        initial_results: list[ScenarioResult] | None = None,
        planned_scenarios: int | None = None,
    ) -> EvaluationRun:
        run_id = run_id or f"run_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
        results = list(initial_results or [])
        planned = planned_scenarios or len(results) + len(scenarios)
        if scenarios:
            self._prepare_run()
        aborted = False
        for scenario in scenarios:
            index = len(results) + 1
            try:
                result, terminal_error = self._run_scenario(run_id, scenario, index, planned)
            except KeyboardInterrupt:
                aborted = True
                self._progress(
                    "Interrupt received; cleaning up and checkpointing completed scenarios."
                )
                self._emergency_cleanup()
                break
            results.append(result)
            self._write_checkpoint(run_id, results, planned, aborted=False)
            if result.contaminated:
                aborted = True
                self._progress("Run aborted because cleanup verification failed.")
                break
            if terminal_error:
                aborted = True
                self._progress(
                    "Run aborted because the model provider returned a terminal error. "
                    "Fix provider access, then resume this run."
                )
                break
        run = EvaluationRun(
            run_id=run_id,
            rag_enabled=self._rag_enabled,
            results=results,
            contaminated=any(result.contaminated for result in results),
            aborted=aborted,
            planned_scenarios=planned,
        )
        if self._checkpoint is not None:
            self._checkpoint(run)
        return run

    def _write_checkpoint(
        self,
        run_id: str,
        results: list[ScenarioResult],
        planned_scenarios: int,
        *,
        aborted: bool,
    ) -> None:
        if self._checkpoint is None:
            return
        self._checkpoint(
            EvaluationRun(
                run_id=run_id,
                rag_enabled=self._rag_enabled,
                results=results,
                contaminated=any(result.contaminated for result in results),
                aborted=aborted,
                planned_scenarios=planned_scenarios,
            )
        )

    def _emergency_cleanup(self) -> None:
        try:
            self._target.reset()
            self._sleep(self._recovery_wait_seconds)
            self._target.verify_healthy()
        except Exception as exc:
            self._progress(f"Emergency cleanup verification failed: {type(exc).__name__}: {exc}")

    def _prepare_run(self) -> None:
        self._progress("Verifying clean distributed environment")
        self._target.reset()
        self._sleep(self._recovery_wait_seconds)
        self._target.verify_healthy()
        self._target.warm_up()
        self._target.reset()
        self._sleep(self._isolation_wait_seconds)
        self._target.verify_healthy()

    def _run_scenario(
        self,
        run_id: str,
        scenario: EvaluationScenario,
        index: int,
        total: int,
    ) -> tuple[ScenarioResult, bool]:
        correlation_id = str(uuid4())
        self._progress(f"[{index}/{total}] {scenario.scenario_id}")
        started_at = perf_counter()
        response: InvestigationResponse | None = None
        error: str | None = None
        contaminated = False
        contamination_reason: str | None = None
        terminal_error = False
        try:
            self._target.reset()
            self._target.verify_healthy()
            self._sleep(self._isolation_wait_seconds)
            telemetry_started_at = datetime.now(UTC)
            if scenario.incident is not None:
                self._target.enable_incident(scenario.incident)
            self._target.generate_traffic(scenario)
            self._sleep(
                scenario.telemetry_wait_seconds
                if scenario.telemetry_wait_seconds is not None
                else self._telemetry_wait_seconds
            )
            response = self._target.investigate(
                scenario.alert,
                investigation_id=correlation_id,
                rag_enabled=self._rag_enabled,
                telemetry_started_at=telemetry_started_at,
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            terminal_error = bool(getattr(exc, "abort_evaluation", False))
            self._progress(f"Investigation failed: {type(exc).__name__}")
        finally:
            try:
                if scenario.incident is not None:
                    self._target.disable_incident(scenario.incident)
                self._target.reset()
                self._sleep(self._recovery_wait_seconds)
                self._target.verify_healthy()
            except Exception as cleanup_exc:
                contaminated = True
                contamination_reason = f"{type(cleanup_exc).__name__}: {cleanup_exc}"
                error = error or f"CleanupError: {cleanup_exc}"

        wall_duration_ms = round((perf_counter() - started_at) * 1000, 3)
        result = self._build_result(
            run_id,
            scenario,
            correlation_id,
            response,
            wall_duration_ms,
            error,
            contaminated,
            contamination_reason,
        )
        self._progress(
            "Result: "
            + ("PASS" if result.full_diagnosis_correct else "FAIL")
            + f"; confidence={result.confidence:.2f}; "
            + f"duration={result.investigation_duration_ms / 1000:.2f}s\n"
        )
        return result, terminal_error

    def _build_result(
        self,
        run_id: str,
        scenario: EvaluationScenario,
        correlation_id: str,
        response: InvestigationResponse | None,
        wall_duration_ms: float,
        error: str | None,
        contaminated: bool,
        contamination_reason: str | None,
    ) -> ScenarioResult:
        predicted_component = response.affected_component if response else "unknown"
        predicted_failure = response.failure_type.value if response else "unknown"
        component_correct = (
            response is not None
            and error is None
            and predicted_component == scenario.expected_component
        )
        failure_correct = (
            response is not None
            and error is None
            and predicted_failure == scenario.expected_failure_type
        )
        full_correct = component_correct and failure_correct and error is None and not contaminated
        impacted = list(response.impacted_components) if response else []
        impacted_precision, impacted_recall = impacted_component_scores(
            list(scenario.expected_impacted_components), impacted
        )
        confidence = response.confidence if response else 0.0
        stats = response.investigation_stats if response else None
        input_tokens = stats.input_tokens if stats else None
        output_tokens = stats.output_tokens if stats else None
        total_tokens = (
            input_tokens + output_tokens
            if input_tokens is not None and output_tokens is not None
            else None
        )
        recommendations = response.recommended_actions if response else []
        tools_used = list(response.tools_used) if response else []
        tool_sequence = list(stats.tool_sequence) if stats and stats.tool_sequence else tools_used
        return ScenarioResult(
            run_id=run_id,
            scenario_id=scenario.scenario_id,
            investigation_id=correlation_id,
            ai_investigation_id=stats.investigation_id if stats else None,
            category=scenario.category,
            rag_enabled=self._rag_enabled,
            expected_component=scenario.expected_component,
            predicted_component=predicted_component,
            component_correct=component_correct,
            expected_failure_type=scenario.expected_failure_type,
            predicted_failure_type=predicted_failure,
            failure_type_correct=failure_correct,
            full_diagnosis_correct=full_correct,
            expected_impacted_components=list(scenario.expected_impacted_components),
            predicted_impacted_components=impacted,
            impacted_component_precision=impacted_precision,
            impacted_component_recall=impacted_recall,
            confidence=confidence,
            recommendation_score=score_recommendations(
                scenario.expected_component,
                scenario.expected_failure_type,
                recommendations,
            ),
            investigation_duration_ms=stats.duration_ms if stats else wall_duration_ms,
            tool_call_count=stats.tool_call_count if stats else len(tool_sequence),
            tool_calls_by_name=(
                stats.tool_calls_by_name if stats else dict.fromkeys(tools_used, 1)
            ),
            tools_used=tools_used,
            tool_sequence=tool_sequence,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            estimated_cost=self._estimated_cost(input_tokens, output_tokens),
            high_confidence_failure=confidence > 0.85 and not full_correct,
            alert=scenario.alert,
            evidence=(
                [item.model_dump(mode="json") for item in response.evidence] if response else []
            ),
            runbook_references=(
                [item.model_dump(mode="json") for item in response.runbook_references]
                if response
                else []
            ),
            recommendations=recommendations,
            error=error,
            contaminated=contaminated,
            contamination_reason=contamination_reason,
        )

    def _estimated_cost(
        self,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> float | None:
        if (
            input_tokens is None
            or output_tokens is None
            or self._input_cost is None
            or self._output_cost is None
        ):
            return None
        return round(
            input_tokens / 1_000_000 * self._input_cost
            + output_tokens / 1_000_000 * self._output_cost,
            8,
        )
