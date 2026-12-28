import streamlit as st
from pydantic import ValidationError

from ui.components.common import render_backend_error
from ui.config import settings
from ui.models import InvestigationResult
from ui.services.backend import BackendClient, BackendError

_EXAMPLE_ALERT = "Orders API latency has increased significantly. Investigate the issue."
_TOOL_ACTIONS = {
    "get_topology": "Inspected distributed topology",
    "get_component_health": "Checked component health",
    "get_component_metrics": "Queried component metrics",
    "compare_components": "Compared peer components",
    "get_service_health": "Checked service health",
    "get_recent_metrics": "Queried recent metrics",
    "get_recent_logs": "Retrieved recent logs",
    "get_request_trace": "Correlated a request trace",
    "get_deployment_info": "Checked deployment metadata",
    "search_runbooks": "Searched operational runbooks",
}


def render(client: BackendClient) -> None:
    st.title("AI Investigation")
    st.caption("Ask the read-only investigator to correlate live telemetry and runbooks.")
    alert = st.text_area(
        "Describe the incident or alert",
        value=_EXAMPLE_ALERT if settings.demo_mode else "",
        placeholder=_EXAMPLE_ALERT,
        height=120,
    )
    if st.button("Investigate", type="primary", disabled=len(alert.strip()) < 10):
        try:
            with st.status("Investigating live system evidence...", expanded=True) as status_box:
                st.write("Calling the FastAPI investigation endpoint")
                result = client.investigate(alert.strip())
                st.write("Validating the structured diagnosis")
                status_box.update(label="Investigation complete", state="complete")
            st.session_state["last_investigation"] = result.model_dump(mode="json")
        except BackendError as exc:
            render_backend_error(str(exc))

    payload = st.session_state.get("last_investigation")
    if payload is None:
        st.info("Enter an alert and select Investigate to begin.")
        return
    try:
        result = InvestigationResult.model_validate(payload)
    except ValidationError:
        render_backend_error("The saved investigation response is malformed.")
        return
    _render_result(result)


def _render_result(result: InvestigationResult) -> None:
    st.divider()
    st.subheader("Diagnosis")
    columns = st.columns(4)
    columns[0].metric("Affected component", result.affected_component)
    columns[1].metric("Component type", result.affected_component_type.replace("_", " ").title())
    columns[2].metric("Failure type", result.failure_type.replace("_", " ").title())
    columns[3].metric("Confidence", f"{result.confidence * 100:.0f}%")

    st.subheader("Impacted Components")
    if result.impacted_components:
        st.write(result.impacted_components)
    else:
        st.caption("No downstream impacted components were identified.")

    st.subheader("Summary")
    st.write(result.summary)

    st.subheader("Evidence")
    if result.evidence:
        for item in result.evidence:
            with st.container(border=True):
                st.markdown(f"**{item.source.title()}**")
                st.caption(f"Component: {item.component_id}")
                st.write(item.finding)
    else:
        st.info("No evidence items were returned.")

    st.subheader("Tools Used")
    st.write([tool for tool in result.tools_used])

    st.subheader("Runbooks Retrieved")
    if result.runbook_references:
        st.dataframe(
            [reference.model_dump() for reference in result.runbook_references],
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.caption("No runbook was cited in this diagnosis.")

    st.subheader("Recommended Actions")
    for index, action in enumerate(result.recommended_actions, start=1):
        st.markdown(f"{index}. {action}")
    st.warning("Recommended actions only. No automated remediation is performed.")

    if result.approval_package:
        pkg = result.approval_package
        st.subheader("Human Approval Package")
        st.warning(
            f"Approval Status: {pkg.approval_status.upper()} — "
            "Explicit human approval is required before any remediation."
        )
        st.markdown(
            f"**Root Cause:** `{pkg.root_cause}` · "
            f"**Component:** `{pkg.affected_component}` · "
            f"**Confidence:** `{pkg.confidence:.2f}`"
        )
        st.markdown(f"**Potential Impact:** {pkg.potential_impact}")
        st.markdown("**Risks:**")
        for risk in pkg.risks:
            st.markdown(f"- {risk}")
        st.markdown("**Validation Plan:**")
        for step in pkg.validation_steps:
            st.markdown(f"- {step}")
        st.markdown("**Rollback Plan:**")
        for step in pkg.rollback_plan:
            st.markdown(f"- {step}")

    with st.expander("Investigation Trace"):
        for index, tool in enumerate(result.tools_used, start=1):
            st.write(f"{index}. {_TOOL_ACTIONS.get(tool, 'Used a read-only tool')}")
        st.write(f"{len(result.tools_used) + 1}. Generated structured diagnosis")
        if result.investigation_stats:
            st.caption(
                f"Investigation ID: {result.investigation_stats.investigation_id} · "
                f"{result.investigation_stats.duration_ms / 1000:.2f}s · "
                f"{result.investigation_stats.tool_call_count} tool calls"
            )
        st.caption("This trace shows observable tool actions, not hidden model reasoning.")
