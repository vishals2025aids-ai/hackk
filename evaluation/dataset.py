import json
from pathlib import Path

from pydantic import ValidationError

from evaluation.models import EvaluationScenario


class ScenarioDatasetError(ValueError):
    pass


def load_scenarios(directory: Path, limit: int | None = None) -> list[EvaluationScenario]:
    if not directory.is_dir():
        raise ScenarioDatasetError(f"Scenario directory does not exist: {directory}")
    scenarios: list[EvaluationScenario] = []
    try:
        for path in sorted(directory.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            records = payload if isinstance(payload, list) else [payload]
            scenarios.extend(EvaluationScenario.model_validate(record) for record in records)
    except (json.JSONDecodeError, OSError, ValidationError, TypeError) as exc:
        raise ScenarioDatasetError("The evaluation scenario dataset is invalid") from exc

    if not scenarios:
        raise ScenarioDatasetError("No evaluation scenarios were discovered")
    scenario_ids = [scenario.scenario_id for scenario in scenarios]
    if len(scenario_ids) != len(set(scenario_ids)):
        raise ScenarioDatasetError("Scenario IDs must be unique")
    return scenarios[:limit] if limit is not None else scenarios


def smoke_scenarios(scenarios: list[EvaluationScenario]) -> list[EvaluationScenario]:
    smoke_ids = (
        "db2_latency_001",
        "redis_connection_001",
        "api1_cpu_001",
        "healthy_001",
    )
    by_id = {scenario.scenario_id: scenario for scenario in scenarios}
    try:
        return [by_id[scenario_id] for scenario_id in smoke_ids]
    except KeyError as exc:
        raise ScenarioDatasetError(f"Missing required smoke scenario: {exc.args[0]}") from exc
