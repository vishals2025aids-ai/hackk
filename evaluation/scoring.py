from collections import Counter
from collections.abc import Iterable
from typing import Any

from evaluation.models import (
    COMPONENT_LABELS,
    FAILURE_LABELS,
    ComponentLabel,
    FailureLabel,
    ScenarioResult,
)

_UNKNOWN_CONCEPTS = (("collect", "monitor", "more evidence", "insufficient evidence"),)
_FAILURE_CONCEPTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "database:high_latency": (
        ("query workload", "slow quer", "expensive quer"),
        ("resource pressure", "execution plan", "query plan", "index"),
        ("route traffic", "remove", "fail over", "failover", "rebalance"),
    ),
    "database:connection_failure": (
        ("connectivity", "connection"),
        ("process", "availability", "database service"),
        ("remove", "route", "fail over", "failover"),
    ),
    "cache:high_latency": (
        ("redis", "cache"),
        ("latency", "slow"),
        ("fallback", "postgres", "database load"),
    ),
    "cache:connection_failure": (
        ("redis availability", "restore redis", "redis service"),
        ("connection", "connectivity", "network"),
        ("fallback", "postgres", "database load"),
    ),
    "api:cpu_saturation": (
        ("cpu-heavy", "cpu intensive", "workload"),
        ("profile", "hot code", "resource usage"),
        ("rebalance", "scale", "rate-limit", "concurrency"),
    ),
    "api:high_latency": (
        ("application latency", "slow request", "request latency"),
        ("profile", "trace", "middleware"),
        ("rebalance", "remove", "route traffic", "scale"),
    ),
    "load_balancer:backend_failure": (
        ("backend health", "unhealthy backend"),
        ("remove", "route", "upstream"),
        ("routing configuration", "load balancer", "nginx"),
    ),
}


def score_recommendations(
    expected_component: ComponentLabel,
    expected_failure_type: FailureLabel,
    recommendations: Iterable[str],
) -> float:
    text = " ".join(recommendations).lower()
    if expected_component == "unknown" or expected_failure_type == "unknown":
        concepts = _UNKNOWN_CONCEPTS
    else:
        component_type = (
            "database"
            if expected_component.startswith("db-")
            else "api"
            if expected_component.startswith("api-")
            else "cache"
            if expected_component == "redis-1"
            else "load_balancer"
        )
        concepts = _FAILURE_CONCEPTS[f"{component_type}:{expected_failure_type}"]
    matched = sum(any(phrase in text for phrase in alternatives) for alternatives in concepts)
    return round(matched / len(concepts), 4)


def component_confusion_matrix(results: list[ScenarioResult]) -> dict[str, dict[str, int]]:
    return _confusion_matrix(
        results,
        COMPONENT_LABELS,
        "expected_component",
        "predicted_component",
    )


def failure_confusion_matrix(results: list[ScenarioResult]) -> dict[str, dict[str, int]]:
    return _confusion_matrix(
        results,
        FAILURE_LABELS,
        "expected_failure_type",
        "predicted_failure_type",
    )


def _confusion_matrix(
    results: list[ScenarioResult],
    labels: tuple[str, ...],
    actual_field: str,
    predicted_field: str,
) -> dict[str, dict[str, int]]:
    matrix = {actual: {predicted: 0 for predicted in labels} for actual in labels}
    for result in results:
        matrix[getattr(result, actual_field)][getattr(result, predicted_field)] += 1
    return matrix


def impacted_component_scores(expected: list[str], predicted: list[str]) -> tuple[float, float]:
    expected_set = set(expected)
    predicted_set = set(predicted)
    overlap = expected_set & predicted_set
    precision = len(overlap) / len(predicted_set) if predicted_set else float(not expected_set)
    recall = len(overlap) / len(expected_set) if expected_set else 1.0
    return round(precision, 4), round(recall, 4)


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile_value
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction, 3)


def aggregate_results(
    run_id: str,
    rag_enabled: bool,
    results: list[ScenarioResult],
    *,
    planned_scenarios: int | None = None,
) -> dict[str, Any]:
    valid = [result for result in results if not result.contaminated]
    full_correct = [result for result in valid if result.full_diagnosis_correct]
    full_incorrect = [result for result in valid if not result.full_diagnosis_correct]
    unknown = [
        result
        for result in valid
        if result.expected_component == "unknown" and result.expected_failure_type == "unknown"
    ]
    false_positive_unknown = [
        result
        for result in unknown
        if result.error is None
        and (result.predicted_component != "unknown" or result.predicted_failure_type != "unknown")
    ]
    durations = [result.investigation_duration_ms for result in valid]
    tool_usage: Counter[str] = Counter()
    sequences: Counter[str] = Counter()
    for result in valid:
        tool_usage.update(result.tool_calls_by_name)
        if result.tool_sequence:
            sequences[" -> ".join(result.tool_sequence)] += 1

    accuracy_by_component = {
        label: _accuracy(
            [result.component_correct for result in valid if result.expected_component == label]
        )
        for label in COMPONENT_LABELS
    }
    accuracy_by_failure_type = {
        label: _accuracy(
            [
                result.failure_type_correct
                for result in valid
                if result.expected_failure_type == label
            ]
        )
        for label in FAILURE_LABELS
    }
    recommendation_by_failure_type = {
        label: _average(
            [
                result.recommendation_score
                for result in valid
                if result.expected_failure_type == label
            ]
        )
        for label in FAILURE_LABELS
    }
    input_available = [result.input_tokens for result in valid if result.input_tokens is not None]
    output_available = [
        result.output_tokens for result in valid if result.output_tokens is not None
    ]
    total_available = [result.total_tokens for result in valid if result.total_tokens is not None]
    costs = [result.estimated_cost for result in valid if result.estimated_cost is not None]
    impacted_precision = [
        result.impacted_component_precision
        for result in valid
        if result.impacted_component_precision is not None
    ]
    impacted_recall = [
        result.impacted_component_recall
        for result in valid
        if result.impacted_component_recall is not None
    ]
    high_confidence_failures = [result for result in valid if result.high_confidence_failure]
    full_accuracy = _accuracy([result.full_diagnosis_correct for result in valid]) or 0.0
    return {
        "run_id": run_id,
        "rag_enabled": rag_enabled,
        "planned_scenarios": planned_scenarios or len(results),
        "total_scenarios": len(results),
        "valid_scenarios": len(valid),
        "contaminated_scenarios": len(results) - len(valid),
        "component_accuracy": _accuracy([result.component_correct for result in valid]) or 0.0,
        "failure_type_accuracy": _accuracy([result.failure_type_correct for result in valid])
        or 0.0,
        "full_diagnosis_accuracy": full_accuracy,
        "unknown_accuracy": _accuracy([result.full_diagnosis_correct for result in unknown]),
        "false_positive_diagnoses": len(false_positive_unknown),
        "accuracy_by_component": accuracy_by_component,
        "accuracy_by_failure_type": accuracy_by_failure_type,
        "confidence": {
            "average": _average([result.confidence for result in valid]),
            "average_correct_full_diagnosis": _average(
                [result.confidence for result in full_correct]
            ),
            "average_incorrect_diagnosis": _average(
                [result.confidence for result in full_incorrect]
            ),
            "average_unknown_cases": _average([result.confidence for result in unknown]),
            "high_confidence_failure_count": len(high_confidence_failures),
        },
        "latency_ms": {
            "average": _average(durations),
            "p50": percentile(durations, 0.50),
            "p95": percentile(durations, 0.95),
            "min": min(durations) if durations else None,
            "max": max(durations) if durations else None,
        },
        "tool_usage": {
            "total_calls": sum(result.tool_call_count for result in valid),
            "average_calls": _average([float(result.tool_call_count) for result in valid]),
            "by_tool": dict(sorted(tool_usage.items())),
            "sequences": dict(sequences.most_common()),
        },
        "efficiency": {
            "tool_calls_per_correct_diagnosis": round(
                sum(result.tool_call_count for result in valid) / len(full_correct), 4
            )
            if full_correct
            else None,
            "average_tool_calls_correct": _average(
                [float(result.tool_call_count) for result in full_correct]
            ),
            "average_tool_calls_incorrect": _average(
                [float(result.tool_call_count) for result in full_incorrect]
            ),
        },
        "impacted_components": {
            "average_precision": _average(impacted_precision),
            "average_recall": _average(impacted_recall),
        },
        "recommendation_score": _average([result.recommendation_score for result in valid]),
        "recommendation_score_by_failure_type": recommendation_by_failure_type,
        "token_usage": {
            "input": sum(input_available) if input_available else None,
            "output": sum(output_available) if output_available else None,
            "total": sum(total_available) if total_available else None,
            "average_total": _average([float(value) for value in total_available]),
            "available_scenarios": len(total_available),
        },
        "estimated_cost": round(sum(costs), 8) if costs else None,
        "execution_errors": sum(result.error is not None for result in results),
        "high_confidence_failures": [result.scenario_id for result in high_confidence_failures],
        "component_confusion_matrix": component_confusion_matrix(valid),
        "failure_type_confusion_matrix": failure_confusion_matrix(valid),
        "resume_summary": (
            f"Evaluated the AI investigator across {len(valid)} controlled distributed "
            f"incident scenarios, achieving "
            f"{(_accuracy([r.component_correct for r in valid]) or 0.0) * 100:.1f}% "
            f"component identification accuracy and {full_accuracy * 100:.1f}% full "
            "root-cause diagnosis accuracy."
        ),
    }


def _accuracy(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _average(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None
