import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from evaluation.config import EvaluationSettings
from evaluation.dataset import load_scenarios, smoke_scenarios
from evaluation.models import EvaluationRun, EvaluationScenario, ScenarioResult
from evaluation.reporting import (
    build_rag_comparison,
    load_summary,
    rewrite_run_outputs,
)
from evaluation.runner import EvaluationRunner
from evaluation.scoring import aggregate_results
from evaluation.target import HttpEvaluationTarget


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the AI incident investigator")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true", help="Run four representative scenarios")
    mode.add_argument("--full", action="store_true", help="Run the explicit full paid benchmark")
    parser.add_argument(
        "--resume",
        type=Path,
        help="Resume a checkpointed run directory; completed non-error scenarios are retained",
    )
    parser.add_argument(
        "--compare-with",
        type=Path,
        help="Optional prior run directory or summary.json from the opposite RAG mode",
    )
    arguments = parser.parse_args()
    settings = EvaluationSettings()
    scenarios = load_scenarios(
        settings.scenarios_dir,
        None if arguments.smoke else settings.scenario_limit,
    )
    if arguments.smoke:
        scenarios = smoke_scenarios(scenarios)

    run_id, run_directory, initial_results = _initialize_run(
        arguments.resume,
        settings,
        scenarios,
    )
    completed_ids = {result.scenario_id for result in initial_results}
    remaining_scenarios = [
        scenario for scenario in scenarios if scenario.scenario_id not in completed_ids
    ]
    if initial_results:
        print(
            f"Resuming {run_id}: retained {len(initial_results)} completed scenarios; "
            f"{len(remaining_scenarios)} remain"
        )

    def checkpoint(partial_run: EvaluationRun) -> None:
        rewrite_run_outputs(partial_run, run_directory)

    target = HttpEvaluationTarget(settings.api_url, settings.request_timeout_seconds)
    try:
        run = EvaluationRunner(
            target,
            rag_enabled=settings.rag_enabled,
            isolation_wait_seconds=settings.isolation_wait_seconds,
            telemetry_wait_seconds=settings.telemetry_wait_seconds,
            recovery_wait_seconds=settings.recovery_wait_seconds,
            input_cost_per_million=settings.input_cost_per_million,
            output_cost_per_million=settings.output_cost_per_million,
            checkpoint=checkpoint,
        ).run(
            remaining_scenarios,
            run_id=run_id,
            initial_results=initial_results,
            planned_scenarios=len(scenarios),
        )
    finally:
        target.close()

    comparison = None
    if arguments.compare_with:
        current_summary = aggregate_results(
            run.run_id,
            run.rag_enabled,
            run.results,
            planned_scenarios=run.planned_scenarios,
        )
        comparison = build_rag_comparison(
            current_summary,
            load_summary(arguments.compare_with),
        )
    _, summary = rewrite_run_outputs(run, run_directory, comparison=comparison)
    print(f"Results written to {run_directory}")
    print(f"Completed: {summary['total_scenarios']} of {summary['planned_scenarios']}")
    print(f"Full diagnosis accuracy: {summary['full_diagnosis_accuracy'] * 100:.1f}%")
    if run.aborted:
        print(
            "Run stopped early. Resolve the reported error and rerun with "
            f"--{'smoke' if arguments.smoke else 'full'} --resume {run_directory}"
        )


def _initialize_run(
    resume_directory: Path | None,
    settings: EvaluationSettings,
    scenarios: list[EvaluationScenario],
) -> tuple[str, Path, list[ScenarioResult]]:
    if resume_directory is None:
        run_id = f"run_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
        suffix = "rag_on" if settings.rag_enabled else "rag_off"
        run_directory = settings.output_dir / f"{run_id}_{suffix}"
        run_directory.mkdir(parents=True, exist_ok=False)
        return run_id, run_directory, []

    run_directory = resume_directory.resolve()
    summary = load_summary(run_directory)
    if bool(summary["rag_enabled"]) != settings.rag_enabled:
        raise ValueError("Resume run RAG mode does not match EVAL_RAG_ENABLED")
    if int(summary.get("planned_scenarios", 0)) != len(scenarios):
        raise ValueError("Resume run does not match the selected smoke/full dataset")
    records = json.loads((run_directory / "scenarios.json").read_text(encoding="utf-8"))
    known_ids = {scenario.scenario_id for scenario in scenarios}
    results = [ScenarioResult.model_validate(record) for record in records]
    if any(result.scenario_id not in known_ids for result in results):
        raise ValueError("Resume run contains scenarios outside the selected dataset")
    retained = [result for result in results if result.error is None and not result.contaminated]
    return str(summary["run_id"]), run_directory, retained


if __name__ == "__main__":
    main()
