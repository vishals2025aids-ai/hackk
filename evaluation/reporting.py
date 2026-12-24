import csv
import json
from pathlib import Path
from typing import Any

from evaluation.models import (
    COMPONENT_LABELS,
    FAILURE_LABELS,
    EvaluationRun,
    ScenarioResult,
)
from evaluation.scoring import aggregate_results

CSV_COLUMNS = [
    "run_id",
    "scenario_id",
    "rag_enabled",
    "expected_component",
    "predicted_component",
    "component_correct",
    "expected_failure_type",
    "predicted_failure_type",
    "failure_type_correct",
    "full_diagnosis_correct",
    "expected_impacted_components",
    "predicted_impacted_components",
    "confidence",
    "recommendation_score",
    "investigation_duration_ms",
    "tool_call_count",
    "tools_used",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "estimated_cost",
    "high_confidence_failure",
]


def write_run_outputs(
    run: EvaluationRun,
    output_root: Path,
    *,
    comparison: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    suffix = "rag_on" if run.rag_enabled else "rag_off"
    run_directory = output_root / f"{run.run_id}_{suffix}"
    run_directory.mkdir(parents=True, exist_ok=False)
    return rewrite_run_outputs(run, run_directory, comparison=comparison)


def rewrite_run_outputs(
    run: EvaluationRun,
    run_directory: Path,
    *,
    comparison: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Rebuild deterministic artifacts from stored measured scenario results."""
    summary = aggregate_results(
        run.run_id,
        run.rag_enabled,
        run.results,
        planned_scenarios=run.planned_scenarios,
    )
    summary["run_contaminated"] = run.contaminated
    summary["run_aborted"] = run.aborted
    if comparison is not None:
        summary["rag_comparison"] = comparison

    _write_json(run_directory / "summary.json", summary)
    _write_json(
        run_directory / "scenarios.json",
        [result.model_dump(mode="json") for result in run.results],
    )
    _write_json(
        run_directory / "component_confusion_matrix.json",
        summary["component_confusion_matrix"],
    )
    _write_json(
        run_directory / "failure_type_confusion_matrix.json",
        summary["failure_type_confusion_matrix"],
    )
    failures = [
        _failure_record(result) for result in run.results if not result.full_diagnosis_correct
    ]
    _write_json(run_directory / "failures.json", failures)
    write_results_csv(run_directory / "results.csv", run.results)
    (run_directory / "report.md").write_text(
        render_markdown_report(summary, run.results, comparison=comparison),
        encoding="utf-8",
    )
    return run_directory, summary


def write_results_csv(path: Path, results: list[ScenarioResult]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for result in results:
            dumped = result.model_dump(mode="json")
            row = {key: dumped.get(key) for key in CSV_COLUMNS}
            for key in (
                "expected_impacted_components",
                "predicted_impacted_components",
                "tools_used",
            ):
                row[key] = json.dumps(row[key], separators=(",", ":"))
            writer.writerow({key: "" if value is None else value for key, value in row.items()})


def build_rag_comparison(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    if first["rag_enabled"] == second["rag_enabled"]:
        raise ValueError("RAG comparison requires one enabled and one disabled run")
    off = first if not first["rag_enabled"] else second
    on = first if first["rag_enabled"] else second
    metric_sources = {
        "component_accuracy": "component_accuracy",
        "failure_type_accuracy": "failure_type_accuracy",
        "full_diagnosis_accuracy": "full_diagnosis_accuracy",
        "unknown_accuracy": "unknown_accuracy",
        "average_recommendation_score": "recommendation_score",
        "average_investigation_ms": ("latency_ms", "average"),
        "average_tool_calls": ("tool_usage", "average_calls"),
        "average_tokens": ("token_usage", "average_total"),
        "estimated_cost": "estimated_cost",
    }
    return {
        "rag_off_run_id": off["run_id"],
        "rag_on_run_id": on["run_id"],
        "metrics": {
            name: {"rag_off": _nested(off, source), "rag_on": _nested(on, source)}
            for name, source in metric_sources.items()
        },
    }


def render_markdown_report(
    summary: dict[str, Any],
    results: list[ScenarioResult],
    *,
    comparison: dict[str, Any] | None = None,
) -> str:
    latency = summary["latency_ms"]
    tool_usage = summary["tool_usage"]
    lines = [
        "# Distributed AI Incident Investigator Evaluation",
        "",
        "## Summary",
        "",
        f"- Run ID: `{summary['run_id']}`",
        f"- RAG enabled: `{str(summary['rag_enabled']).lower()}`",
        f"- Executed scenarios: {summary['total_scenarios']} of {summary['planned_scenarios']}",
        f"- Valid scenarios: {summary['valid_scenarios']}",
        f"- Contaminated scenarios: {summary['contaminated_scenarios']}",
        f"- Execution errors: {summary['execution_errors']}",
        "",
        summary["resume_summary"],
        "",
        "## Component Identification Accuracy",
        "",
        f"Component accuracy: {_percent(summary['component_accuracy'])}.",
        "",
        "## Failure Type Accuracy",
        "",
        f"Failure-type accuracy: {_percent(summary['failure_type_accuracy'])}.",
        "",
        "## Full Diagnosis Accuracy",
        "",
        f"Full diagnosis accuracy: {_percent(summary['full_diagnosis_accuracy'])}. This is the primary benchmark and requires both labels to match.",
        "",
        "## Healthy / Unknown Performance",
        "",
        f"- Unknown accuracy: {_percent(summary['unknown_accuracy'])}",
        f"- False-positive diagnoses: {summary['false_positive_diagnoses']}",
        "",
        "## Accuracy by Component",
        "",
        "| Expected component | Accuracy |",
        "| --- | ---: |",
    ]
    lines.extend(
        f"| `{label}` | {_percent(summary['accuracy_by_component'][label])} |"
        for label in COMPONENT_LABELS
    )
    lines.extend(
        [
            "",
            "## Accuracy by Failure Type",
            "",
            "| Expected failure type | Accuracy |",
            "| --- | ---: |",
        ]
    )
    lines.extend(
        f"| `{label}` | {_percent(summary['accuracy_by_failure_type'][label])} |"
        for label in FAILURE_LABELS
    )
    lines.extend(["", "## Component Confusion Matrix", ""])
    lines.extend(_matrix_table(summary["component_confusion_matrix"], COMPONENT_LABELS))
    lines.extend(["", "## Failure Confusion Matrix", ""])
    lines.extend(_matrix_table(summary["failure_type_confusion_matrix"], FAILURE_LABELS))
    lines.extend(["", "## RAG ON vs RAG OFF", ""])
    if comparison:
        lines.extend(_comparison_table(comparison))
    else:
        lines.append("No paired comparison was supplied for this run.")
    lines.extend(
        [
            "",
            "## Investigation Latency",
            "",
            f"- Average: {_number(latency['average'])} ms",
            f"- p50: {_number(latency['p50'])} ms",
            f"- p95: {_number(latency['p95'])} ms",
            f"- Fastest: {_number(latency['min'])} ms",
            f"- Slowest: {_number(latency['max'])} ms",
            "",
            "## Tool Usage",
            "",
            f"- Total calls: {tool_usage['total_calls']}",
            f"- Average calls: {_number(tool_usage['average_calls'])}",
            f"- Calls per correct diagnosis: {_number(summary['efficiency']['tool_calls_per_correct_diagnosis'])}",
            f"- Average calls on correct diagnoses: {_number(summary['efficiency']['average_tool_calls_correct'])}",
            f"- Average calls on incorrect diagnoses: {_number(summary['efficiency']['average_tool_calls_incorrect'])}",
            "",
            "| Tool | Calls |",
            "| --- | ---: |",
        ]
    )
    lines.extend(f"| `{tool}` | {count} |" for tool, count in tool_usage["by_tool"].items())
    lines.extend(
        [
            "",
            "## Recommendation Quality",
            "",
            f"Average deterministic concept-coverage score: {_number(summary['recommendation_score'])}. The heuristic checks transparent operational concepts and is not an LLM judge.",
            f"Impacted-component precision: {_number(summary['impacted_components']['average_precision'])}; recall: {_number(summary['impacted_components']['average_recall'])}.",
            "",
            "## High-Confidence Failures",
            "",
        ]
    )
    high_confidence = [result for result in results if result.high_confidence_failure]
    if high_confidence:
        lines.extend(
            f"- `{result.scenario_id}`: predicted `{result.predicted_component}` + `{result.predicted_failure_type}` at {result.confidence:.2f}."
            for result in high_confidence
        )
    else:
        lines.append("No incorrect full diagnosis exceeded 0.85 confidence.")
    lines.extend(["", "## Failed Scenario Analysis", ""])
    failures = [result for result in results if not result.full_diagnosis_correct]
    if not failures:
        lines.append("No failed scenarios in this run.")
    else:
        lines.extend(
            [
                "| Scenario | Category | Expected | Predicted | Confidence | Tools | Latency ms |",
                "| --- | --- | --- | --- | ---: | --- | ---: |",
            ]
        )
        for result in failures:
            lines.append(
                f"| `{result.scenario_id}` | {_failure_category(result)} | "
                f"`{result.expected_component}` + `{result.expected_failure_type}` | "
                f"`{result.predicted_component}` + `{result.predicted_failure_type}` | "
                f"{result.confidence:.2f} | {', '.join(result.tools_used) or 'none'} | "
                f"{result.investigation_duration_ms:.3f} |"
            )
        lines.append("")
        lines.append(
            "Detailed evidence, logs/traces returned as evidence, runbooks, errors, and tool sequences are in `failures.json`."
        )
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- Model outputs can vary between runs; confidence is not a calibrated probability.",
            "- Prometheus counters are isolated with scenario timestamps and deltas rather than reset.",
            "- Logs are cleared at scenario boundaries and filtered by the scenario start time.",
            "- Impact and recommendation scores are secondary deterministic heuristics.",
            "- Contaminated scenarios are excluded from aggregate accuracy and stop the run.",
            "- Cost is unavailable unless per-million-token rates are configured.",
            "",
        ]
    )
    return "\n".join(lines)


def _failure_record(result: ScenarioResult) -> dict[str, Any]:
    payload = result.model_dump(mode="json")
    payload["failure_category"] = _failure_category(result)
    payload["telemetry_evidence_used"] = payload.pop("evidence")
    payload["relevant_logs_traces"] = [
        item
        for item in payload["telemetry_evidence_used"]
        if item.get("source") in {"logs", "trace"}
    ]
    return payload


def _failure_category(result: ScenarioResult) -> str:
    if result.error is not None:
        return "Execution error"
    expected_unknown = (
        result.expected_component == "unknown" and result.expected_failure_type == "unknown"
    )
    predicted_unknown = (
        result.predicted_component == "unknown" and result.predicted_failure_type == "unknown"
    )
    if expected_unknown and not predicted_unknown:
        return "False positive on healthy system"
    if not expected_unknown and predicted_unknown:
        return "Unknown when diagnosis was possible"
    if result.component_correct and not result.failure_type_correct:
        return "Correct component, wrong failure"
    if not result.component_correct and result.failure_type_correct:
        return "Wrong component, correct failure"
    if result.contaminated:
        return "Contaminated evaluation"
    return "Both wrong"


def load_summary(path: Path) -> dict[str, Any]:
    summary_path = path / "summary.json" if path.is_dir() else path
    return json.loads(summary_path.read_text(encoding="utf-8"))


def write_comparison(output_dir: Path, comparison: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "rag_comparison.json", comparison)
    (output_dir / "rag_comparison.md").write_text(
        "# Distributed RAG Evaluation Comparison\n\n"
        + "\n".join(_comparison_table(comparison))
        + "\n",
        encoding="utf-8",
    )


def _comparison_table(comparison: dict[str, Any]) -> list[str]:
    rows = ["| Metric | RAG OFF | RAG ON |", "| --- | ---: | ---: |"]
    labels = {
        "component_accuracy": "Component accuracy",
        "failure_type_accuracy": "Failure-type accuracy",
        "full_diagnosis_accuracy": "Full diagnosis accuracy",
        "unknown_accuracy": "Unknown accuracy",
        "average_recommendation_score": "Recommendation score",
        "average_investigation_ms": "Average investigation ms",
        "average_tool_calls": "Average tool calls",
        "average_tokens": "Average tokens",
        "estimated_cost": "Estimated cost",
    }
    for key, label in labels.items():
        values = comparison["metrics"][key]
        formatter = _percent if key.endswith("accuracy") else _number
        rows.append(f"| {label} | {formatter(values['rag_off'])} | {formatter(values['rag_on'])} |")
    return rows


def _matrix_table(matrix: dict[str, dict[str, int]], labels: tuple[str, ...]) -> list[str]:
    rows = [
        "| Actual / Predicted | " + " | ".join(labels) + " |",
        "| --- | " + " | ".join("---:" for _ in labels) + " |",
    ]
    rows.extend(
        f"| `{actual}` | "
        + " | ".join(str(matrix[actual][predicted]) for predicted in labels)
        + " |"
        for actual in labels
    )
    return rows


def _nested(payload: dict[str, Any], source: str | tuple[str, str]) -> Any:
    return payload[source] if isinstance(source, str) else payload[source[0]][source[1]]


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _percent(value: float | None) -> str:
    return "unavailable" if value is None else f"{value * 100:.1f}%"


def _number(value: float | int | None) -> str:
    return "unavailable" if value is None else f"{value:.4f}".rstrip("0").rstrip(".")
