import streamlit as st


def health_indicator(label: str, status: str) -> None:
    healthy = status.lower() == "healthy"
    st.metric(label, "Healthy" if healthy else "Degraded")
    st.caption("● Operational" if healthy else "● Attention required")


def render_backend_error(message: str) -> None:
    st.error(message, icon="⚠️")
