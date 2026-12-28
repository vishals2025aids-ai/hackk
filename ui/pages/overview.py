import streamlit as st

from ui.components.charts import line_chart
from ui.components.common import health_indicator, render_backend_error
from ui.services.backend import BackendClient, BackendError


def render(client: BackendClient) -> None:
    st.title("System Overview")
    st.caption("Live health, deployment identity, and recent operational telemetry.")
    if st.button("Refresh", key="overview_refresh"):
        st.rerun()

    try:
        health = client.health()
        deployment = client.deployment()
    except BackendError as exc:
        render_backend_error(str(exc))
        return

    st.subheader("Distributed topology")
    try:
        topology = client.get_topology()
        status_icons = {"healthy": "OK", "degraded": "WARN", "unhealthy": "DOWN"}
        topology_columns = st.columns(4)
        for index, node in enumerate(topology.nodes):
            with topology_columns[index % len(topology_columns)]:
                st.metric(node.display_name, node.status.title())
                st.caption(f"{status_icons[node.status]} · {node.component_type.replace('_', ' ')}")
    except BackendError as exc:
        st.warning(f"Distributed topology unavailable: {exc}")

    health_columns = st.columns(3)
    with health_columns[0]:
        health_indicator("API", health.status)
    with health_columns[1]:
        health_indicator("PostgreSQL", health.database)
    with health_columns[2]:
        health_indicator("Redis", health.redis)

    with st.expander("Deployment", expanded=False):
        columns = st.columns(3)
        columns[0].metric("Version", deployment.app_version)
        columns[1].metric("Deployment", deployment.deployment_id)
        columns[2].metric("Environment", deployment.environment)

    try:
        summary = client.metrics_summary()
    except BackendError as exc:
        render_backend_error(f"Metrics summary unavailable: {exc}")
        return

    endpoint_latencies = [item.avg_latency_ms for item in summary.http.endpoints.values()]
    metrics_columns = st.columns(4)
    metrics_columns[0].metric(
        "Recent HTTP latency",
        f"{max(endpoint_latencies, default=0):.1f} ms",
        help="Highest endpoint average in the current bounded window.",
    )
    metrics_columns[1].metric("Requests", f"{summary.http.total_requests:.0f}")
    metrics_columns[2].metric("Error rate", f"{summary.http.error_rate * 100:.1f}%")
    metrics_columns[3].metric("DB query latency", f"{summary.database.avg_query_ms:.1f} ms")

    dependency_columns = st.columns(4)
    dependency_columns[0].metric("Redis errors", f"{summary.redis.errors:.0f}")
    dependency_columns[1].metric("Cache hits", f"{summary.redis.cache_hits:.0f}")
    dependency_columns[2].metric("CPU", f"{summary.process.cpu_percent:.1f}%")
    dependency_columns[3].metric("Memory", f"{summary.process.memory_mb:.1f} MB")

    st.subheader("Recent telemetry")
    try:
        history = client.metrics_timeseries(minutes=15)
    except BackendError as exc:
        render_backend_error(f"Metrics history unavailable: {exc}")
        return

    left, right = st.columns(2)
    with left:
        st.markdown("**HTTP request latency**")
        line_chart(
            history.series,
            ["http_latency_ms"],
            {"http_latency_ms": "HTTP latency"},
            y_label="Milliseconds",
        )
        st.markdown("**Redis cache activity and errors**")
        line_chart(
            history.series,
            [
                "redis_cache_hits_per_second",
                "redis_cache_misses_per_second",
                "redis_errors_per_second",
            ],
            {
                "redis_cache_hits_per_second": "Cache hits/s",
                "redis_cache_misses_per_second": "Cache misses/s",
                "redis_errors_per_second": "Redis errors/s",
            },
            y_label="Events per second",
        )
    with right:
        st.markdown("**Database query duration**")
        line_chart(
            history.series,
            ["db_query_ms"],
            {"db_query_ms": "DB query duration"},
            y_label="Milliseconds",
        )
        st.markdown("**Process CPU usage**")
        line_chart(
            history.series,
            ["cpu_percent"],
            {"cpu_percent": "CPU"},
            y_label="Percent",
        )

    st.subheader("Auto-Detected Incidents")
    try:
        detected = backend.get_json("/incidents/detected")
    except Exception:
        detected = []
    if not detected:
        st.caption("No auto-detected incidents recorded yet.")
    else:
        for inc in detected[:10]:
            inc_id = inc.get("incident_id", "")
            res_status = inc.get("resolution_status", "open")
            st.markdown(
                f"- **{inc.get('component_id')}** (`{inc.get('failure_type')}`, "
                f"severity: `{inc.get('severity')}`) · ID: `{inc_id}` · "
                f"Detected: `{inc.get('detected_at')}` · "
                f"Status: `{res_status}` · "
                f"Investigation: `{inc.get('investigation_status')}` · "
                f"Root Cause: `{inc.get('root_cause') or 'pending'}` · "
                f"Approval: `{inc.get('approval_status', 'pending').upper()}`"
            )
            if res_status == "open" and inc_id:
                if st.button("Resolve", key=f"resolve_{inc_id}"):
                    backend.post_json(f"/incidents/detected/{inc_id}/resolve", {})
                    st.rerun()
