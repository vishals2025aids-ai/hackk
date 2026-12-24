import streamlit as st

from ui.components.common import render_backend_error
from ui.services.backend import BackendClient, BackendError


def render(client: BackendClient) -> None:
    st.title("Incident Lab")
    st.info(
        "Component-specific incident controls and traffic generation now live in the "
        "Architecture Playground. This page remains as a concise active-state summary."
    )
    try:
        deployment = client.deployment()
        states = client.incidents()
    except BackendError as exc:
        render_backend_error(str(exc))
        return
    if deployment.environment.lower() != "local":
        st.warning("Incident controls are unavailable outside the local environment.")
        return

    active = [state for state in states if state.enabled]
    if not active:
        st.success("No component failures are active.")
        return
    st.warning("Active developer-injected failures")
    st.dataframe(
        [
            {
                "Component": state.component_id,
                "Failure": state.failure_type.replace("_", " ").title(),
                "Enabled at": state.enabled_at,
            }
            for state in active
            if state.failure_type
        ],
        hide_index=True,
        use_container_width=True,
    )
