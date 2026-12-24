import html

import streamlit as st

from ui.models import ComponentDetail, TopologyResponse
from ui.services.backend import BackendClient, BackendError

STATUS_STYLE = {
    "healthy": ("#2e7d32", "OK"),
    "degraded": ("#ed6c02", "WARN"),
    "unhealthy": ("#c62828", "DOWN"),
}
FAILURE_LABELS = {
    "high_latency": "High Latency",
    "connection_failure": "Connection Failure",
    "cpu_saturation": "CPU Saturation",
    "backend_failure": "Backend Failure",
}
TRAFFIC_LABELS = {
    "orders": "Orders Traffic",
    "products": "Products Traffic",
    "mixed": "Mixed Traffic",
    "cpu": "CPU Workload",
}


def _dot(topology: TopologyResponse) -> str:
    lines = [
        "digraph topology {",
        'rankdir="TB";',
        'graph [bgcolor="transparent", pad="0.25", nodesep="0.45", ranksep="0.65"];',
        'node [shape="box", style="rounded,filled", fontname="Arial", fontcolor="white"];',
        'edge [color="#78909c", fontname="Arial", fontsize="9"];',
    ]
    for node in topology.nodes:
        color, marker = STATUS_STYLE[node.status]
        label = html.escape(
            f"{node.display_name}\n{node.component_type.replace('_', ' ').title()}"
            f"\n{marker}: {node.status.title()}"
        ).replace("\n", "\\n")
        lines.append(f'"{node.component_id}" [label="{label}", fillcolor="{color}"];')
    for edge in topology.edges:
        relationship = html.escape(edge.relationship.replace("_", " "))
        lines.append(f'"{edge.source}" -> "{edge.target}" [label="{relationship}"];')
    lines.append("}")
    return "\n".join(lines)


def _format_metric(name: str, value: float | bool | None) -> str:
    if value is None:
        return "Unavailable"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    label = name.lower()
    if "rate" in label and "error_rate" not in label and "backend_error_rate" not in label:
        return f"{value:.3f}/s"
    if "latency" in label:
        return f"{value:.2f} ms"
    if "error_rate" in label:
        return f"{value * 100:.2f}%"
    if "percent" in label:
        return f"{value:.2f}%"
    if "memory_mb" in label:
        return f"{value:.2f} MB"
    return f"{value:.3f}"


def _render_inspector(detail: ComponentDetail) -> None:
    st.subheader(f"Component: {detail.display_name}")
    identity = st.columns(3)
    identity[0].metric("Component ID", detail.component_id)
    identity[1].metric("Type", detail.component_type.replace("_", " ").title())
    identity[2].metric("Status", detail.status.title())

    left, right = st.columns(2)
    with left:
        st.markdown("**Metadata**")
        if detail.metadata:
            st.dataframe(
                [{"Field": key, "Value": value} for key, value in detail.metadata.items()],
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.caption("No component metadata.")
    with right:
        st.markdown("**Connections**")
        st.write("Upstream: " + (", ".join(detail.upstream_components) or "None"))
        st.write("Downstream: " + (", ".join(detail.downstream_components) or "None"))

    st.markdown("**Recent metric summary (5 minutes)**")
    if not detail.metrics.get("metrics_available", False):
        st.warning("Prometheus metrics are currently unavailable; health status is still shown.")
        return
    rows = [
        {
            "Metric": name.replace("_", " ").title(),
            "Value": _format_metric(name, value),
        }
        for name, value in detail.metrics.items()
        if name != "metrics_available"
    ]
    st.dataframe(rows, hide_index=True, use_container_width=True)


def _render_failure_controls(client: BackendClient, component_id: str) -> None:
    st.subheader("Failure controls")
    st.warning("Developer-only controls for the local simulation environment.")
    try:
        states = {state.component_id: state for state in client.incidents()}
        catalog = client.supported_failures()
    except BackendError as exc:
        st.error(f"Failure controls unavailable: {exc}")
        return

    active = states.get(component_id)
    active_failure = active.failure_type if active and active.enabled else None
    st.markdown(
        "**Injected Failure:** "
        + (FAILURE_LABELS.get(active_failure, active_failure) if active_failure else "None")
    )
    failures = catalog.get(component_id, [])
    selected_failure = st.selectbox(
        "Available failure",
        failures,
        format_func=lambda failure: FAILURE_LABELS[failure],
        disabled=not failures,
        key=f"failure_{component_id}",
    )
    inject_column, clear_column = st.columns(2)
    if inject_column.button(
        "Inject Failure",
        disabled=not failures or active_failure == selected_failure,
        use_container_width=True,
    ):
        try:
            client.enable_component_failure(component_id, selected_failure)
            st.rerun()
        except BackendError as exc:
            st.error(f"Could not inject failure: {exc}")
    if clear_column.button(
        "Clear Failure",
        disabled=active_failure is None,
        use_container_width=True,
    ):
        try:
            client.clear_component_failure(component_id)
            st.rerun()
        except BackendError as exc:
            st.error(f"Could not clear failure: {exc}")


def _render_traffic_controls(client: BackendClient) -> None:
    st.subheader("Traffic generation")
    st.caption("All generated requests use the configured Nginx load-balancer endpoint.")
    traffic_type = st.selectbox(
        "Traffic type",
        list(TRAFFIC_LABELS),
        format_func=lambda value: TRAFFIC_LABELS[value],
    )
    request_column, concurrency_column = st.columns(2)
    request_count = request_column.number_input(
        "Request count",
        min_value=1,
        max_value=200,
        value=20,
        step=1,
    )
    concurrency = concurrency_column.number_input(
        "Concurrency",
        min_value=1,
        max_value=20,
        value=3,
        step=1,
    )
    if not st.button("Generate Traffic", type="primary", use_container_width=True):
        return
    try:
        with st.spinner("Sending bounded traffic through Nginx..."):
            result = client.generate_traffic(
                traffic_type,
                int(request_count),
                int(concurrency),
            )
    except BackendError as exc:
        st.error(f"Traffic generation failed: {exc}")
        return
    columns = st.columns(4)
    columns[0].metric("Requested", result.requested)
    columns[1].metric("Completed", result.completed)
    columns[2].metric("Failed", result.failed)
    columns[3].metric("Duration", f"{result.duration_ms:.0f} ms")
    st.write("Status codes", result.status_codes)
    st.write("API instances", result.api_instances)
    st.info("Refresh the topology to inspect the resulting health and telemetry.")


def render(client: BackendClient) -> None:
    st.title("Architecture Playground")
    st.caption("Read-only topology, live component health, and summarized telemetry.")
    if st.button("Refresh", key="topology_refresh"):
        st.rerun()

    try:
        topology = client.get_topology()
    except BackendError as exc:
        st.error(f"Topology unavailable: {exc}")
        return

    st.graphviz_chart(_dot(topology), use_container_width=True)
    component_by_id = {node.component_id: node for node in topology.nodes}
    selected = st.selectbox(
        "Inspect component",
        options=list(component_by_id),
        format_func=lambda component_id: component_by_id[component_id].display_name,
    )
    try:
        detail = client.get_component(selected)
    except BackendError as exc:
        st.error(f"Component details unavailable: {exc}")
        return
    _render_inspector(detail)
    _render_failure_controls(client, selected)
    _render_traffic_controls(client)
