import streamlit as st


def render() -> None:
    st.title("Architecture / About")
    st.caption("A controlled, measurable AI incident-investigation environment.")

    st.subheader("System architecture")
    st.code(
        """User
  |
  v
Streamlit Dashboard
  |
  v
FastAPI
  |-- PostgreSQL
  |-- Redis
  |-- Prometheus
  `-- AI Investigator
        |-- Health Tool
        |-- Metrics Tool
        |-- Logs Tool
        |-- Deployment Tool
        `-- Runbook Search -> PostgreSQL + pgvector
                                  |
                                  v
                           Groq-hosted LLM

Evaluation Runner
  |
  v
Controlled Incidents -> Real Traffic -> AI Investigator
                                           |
                                           v
                              Scoring + CSV/JSON/Markdown""",
        language="text",
    )

    st.subheader("Problem")
    st.write(
        "Production incident investigation requires correlating logs, metrics, "
        "deployments, dependencies, and operational documentation."
    )
    st.subheader("Approach")
    st.write(
        "This project creates controlled production-like failures and gives an AI "
        "investigator access to real telemetry through bounded read-only tools."
    )
    st.subheader("Evaluation")
    st.write(
        "The investigator is tested against varied labeled scenarios. Ground truth stays "
        "inside the evaluation runner and is never included in the AI request."
    )
    st.subheader("Safety")
    st.write(
        "The AI recommends possible remediation but never executes changes. Incident "
        "controls are local-only and all AI tools are read-only."
    )
    st.subheader("Data")
    st.write(
        "Incident definitions are synthetic and deliberately injected. The resulting HTTP "
        "requests, SQL operations, logs, metrics, cache failures, and CPU work come from "
        "the real running Docker services rather than fabricated dashboard data."
    )
