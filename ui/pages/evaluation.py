from typing import Any

import pandas as pd
import streamlit as st

from ui.components.common import render_backend_error
from ui.services.evaluation import EvaluationDataError, EvaluationRepository

_COMPONENTS = [
    "load-balancer",
    "api-1",
    "api-2",
    "redis-1",
    "db-1",
    "db-2",
    "db-3",
    "unknown",
]
_FAILURES = [
    "high_latency",
    "connection_failure",
    "cpu_saturation",
    "backend_failure",
    "unknown",
]


def render(repository: EvaluationRepository) -> None:
    st.title("Evaluation")
    st.caption(
        "Exact component and failure-type performance from controlled scenarios with hidden ground truth."
    )
    catalog = repository.catalog()
    for warning in catalog.warnings:
        st.warning(warning)
    if not catalog.runs:
        st.info(
            "No Phase E results are available. Run `python -m evaluation.run --smoke` "
            "or explicitly run `python -m evaluation.run --full`."
        )
        return

    labels = {
        run.directory_name: (
            f"{run.summary['run_id']} · RAG {'ON' if run.summary['rag_enabled'] else 'OFF'}"
        )
        for run in catalog.runs
    }
    selected_name = st.selectbox(
        "Evaluation run", options=list(labels), format_func=lambda name: labels[name]
    )
    try:
        run = repository.load_run(selected_name)
    except EvaluationDataError as exc:
        render_backend_error(str(exc))
        return
    summary = run.info.summary

    headline = st.columns(4)
    headline[0].metric("Component Accuracy", _percent(summary.get("component_accuracy")))
    headline[1].metric("Failure Type Accuracy", _percent(summary.get("failure_type_accuracy")))
    headline[2].metric("Full Diagnosis Accuracy", _percent(summary.get("full_diagnosis_accuracy")))
    headline[3].metric("Unknown Accuracy", _percent(summary.get("unknown_accuracy")))

    second_row = st.columns(3)
    second_row[0].metric(
        "Average Investigation Time",
        f"{_number(summary.get('latency_ms', {}).get('average'))} ms",
    )
    second_row[1].metric(
        "Average Tool Calls", _number(summary.get("tool_usage", {}).get("average_calls"))
    )
    second_row[2].metric("Recommendation Score", _number(summary.get("recommendation_score")))

    if summary.get("run_contaminated"):
        st.error("This run is contaminated and was stopped after cleanup verification failed.")

    st.subheader("RAG OFF versus RAG ON")
    try:
        comparison = repository.latest_comparison() or summary.get("rag_comparison")
    except EvaluationDataError as exc:
        comparison = None
        st.warning(str(exc))
    if comparison:
        st.dataframe(_comparison_rows(comparison), hide_index=True, use_container_width=True)
    else:
        st.info("A paired RAG comparison has not been generated yet.")

    left, right = st.columns(2)
    with left:
        st.subheader("Accuracy by Component")
        st.bar_chart(
            _accuracy_frame(summary.get("accuracy_by_component", {}), _COMPONENTS),
            y="accuracy",
            y_label="Accuracy",
            height=310,
        )
    with right:
        st.subheader("Accuracy by Failure Type")
        st.bar_chart(
            _accuracy_frame(summary.get("accuracy_by_failure_type", {}), _FAILURES),
            y="accuracy",
            y_label="Accuracy",
            height=310,
        )

    matrix_left, matrix_right = st.columns(2)
    with matrix_left:
        st.subheader("Component Confusion Matrix")
        st.dataframe(
            _matrix_frame(run.component_confusion_matrix, _COMPONENTS),
            use_container_width=True,
        )
    with matrix_right:
        st.subheader("Failure Type Confusion Matrix")
        st.dataframe(
            _matrix_frame(run.failure_type_confusion_matrix, _FAILURES),
            use_container_width=True,
        )

    st.subheader("Tokens and Cost")
    token_usage = summary.get("token_usage", {})
    if token_usage.get("total") is None:
        st.info("Token or cost information unavailable.")
    else:
        token_columns = st.columns(4)
        token_columns[0].metric(
            "Average input tokens", _average(_numeric_column(run.results, "input_tokens"))
        )
        token_columns[1].metric(
            "Average output tokens", _average(_numeric_column(run.results, "output_tokens"))
        )
        token_columns[2].metric("Total tokens", token_usage.get("total"))
        token_columns[3].metric(
            "Estimated cost",
            "Unavailable"
            if summary.get("estimated_cost") is None
            else f"${summary['estimated_cost']:.8f}",
        )

    st.subheader("Failed Investigation Explorer")
    if not run.failures:
        st.success("No failed investigations in this run.")
        return
    filters = st.columns(4)
    component_filter = filters[0].selectbox("Expected component", ["All", *_COMPONENTS])
    failure_filter = filters[1].selectbox("Expected failure type", ["All", *_FAILURES])
    rag_filter = filters[2].selectbox("RAG enabled", ["All", "Yes", "No"])
    confidence_filter = filters[3].selectbox("High-confidence failure", ["All", "Yes", "No"])
    failures = [
        failure
        for failure in run.failures
        if (component_filter == "All" or failure.get("expected_component") == component_filter)
        and (failure_filter == "All" or failure.get("expected_failure_type") == failure_filter)
        and (rag_filter == "All" or bool(failure.get("rag_enabled")) == (rag_filter == "Yes"))
        and (
            confidence_filter == "All"
            or bool(failure.get("high_confidence_failure")) == (confidence_filter == "Yes")
        )
    ]
    if not failures:
        st.info("No failed investigations match these filters.")
        return

    selected_failure = st.selectbox(
        "Failed scenario", [failure.get("scenario_id", "unknown") for failure in failures]
    )
    failure = next(item for item in failures if item.get("scenario_id") == selected_failure)
    failure_columns = st.columns(4)
    failure_columns[0].metric("Expected component", failure.get("expected_component", "unknown"))
    failure_columns[1].metric("Predicted component", failure.get("predicted_component", "unknown"))
    failure_columns[2].metric("Expected failure", failure.get("expected_failure_type", "unknown"))
    failure_columns[3].metric("Predicted failure", failure.get("predicted_failure_type", "unknown"))
    detail_columns = st.columns(4)
    detail_columns[0].metric("Category", failure.get("failure_category", "unknown"))
    detail_columns[1].metric("Confidence", _percent(failure.get("confidence")))
    detail_columns[2].metric("Latency", f"{_number(failure.get('investigation_duration_ms'))} ms")
    detail_columns[3].metric("Tool calls", failure.get("tool_call_count", 0))
    st.markdown("**Alert**")
    st.write(failure.get("alert", "Unavailable"))
    st.markdown("**Tool sequence**")
    st.write(" → ".join(failure.get("tool_sequence", [])) or "None")
    st.markdown("**Retrieved runbooks**")
    references = failure.get("runbook_references", [])
    if references:
        st.dataframe(references, hide_index=True, use_container_width=True)
    else:
        st.caption("None")
    with st.expander("Telemetry evidence used"):
        st.json(failure.get("telemetry_evidence_used", []))
    with st.expander("Relevant logs and traces"):
        st.json(failure.get("relevant_logs_traces", []))


def _accuracy_frame(values: dict[str, Any], labels: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {"label": labels, "accuracy": [values.get(label) for label in labels]}
    ).set_index("label")


def _matrix_frame(matrix: dict[str, dict[str, int]], labels: list[str]) -> pd.DataFrame:
    frame = pd.DataFrame(matrix).T.reindex(index=labels, columns=labels, fill_value=0)
    frame.index.name = "Actual"
    frame.columns.name = "Predicted"
    return frame


def _comparison_rows(comparison: dict[str, Any]) -> list[dict[str, Any]]:
    labels = {
        "component_accuracy": "Component Accuracy",
        "failure_type_accuracy": "Failure Type Accuracy",
        "full_diagnosis_accuracy": "Full Diagnosis Accuracy",
        "unknown_accuracy": "Unknown Accuracy",
        "average_recommendation_score": "Recommendation Score",
        "average_investigation_ms": "Avg Investigation Time (ms)",
        "average_tool_calls": "Avg Tool Calls",
        "average_tokens": "Avg Tokens",
        "estimated_cost": "Estimated Cost",
    }
    return [
        {"Metric": label, "RAG OFF": values.get("rag_off"), "RAG ON": values.get("rag_on")}
        for key, label in labels.items()
        if (values := comparison.get("metrics", {}).get(key)) is not None
    ]


def _numeric_column(rows: list[dict[str, str]], key: str) -> list[float]:
    values = []
    for row in rows:
        try:
            if row.get(key, "") != "":
                values.append(float(row[key]))
        except (TypeError, ValueError):
            continue
    return values


def _average(values: list[float]) -> str:
    return "Unavailable" if not values else f"{sum(values) / len(values):,.0f}"


def _percent(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "Unavailable"


def _number(value: Any) -> str:
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "Unavailable"
