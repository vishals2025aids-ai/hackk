import streamlit as st

from ui.config import settings
from ui.pages import about, evaluation, incident_lab, investigation, overview, playground
from ui.services.backend import BackendClient
from ui.services.evaluation import EvaluationRepository

st.set_page_config(
    page_title="AI Incident Response Engineer",
    page_icon="🛠️",
    layout="wide",
)

st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1400px;}
      [data-testid="stMetric"] {border: 1px solid rgba(128,128,128,.22); border-radius: .6rem; padding: .8rem;}
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def backend_client() -> BackendClient:
    return BackendClient(
        settings.api_base_url,
        settings.api_timeout_seconds,
        investigation_timeout_seconds=settings.investigation_timeout_seconds,
    )


@st.cache_resource
def evaluation_repository() -> EvaluationRepository:
    return EvaluationRepository(settings.evaluation_results_dir)


client = backend_client()
repository = evaluation_repository()

navigation = st.navigation(
    [
        st.Page(
            lambda: overview.render(client),
            title="Overview",
            icon="🏠",
            url_path="overview",
            default=True,
        ),
        st.Page(
            lambda: playground.render(client),
            title="Architecture Playground",
            icon="🗺️",
            url_path="architecture-playground",
        ),
        st.Page(
            lambda: incident_lab.render(client),
            title="Incident Lab",
            icon="🧪",
            url_path="incident-lab",
        ),
        st.Page(
            lambda: investigation.render(client),
            title="AI Investigation",
            icon="🔎",
            url_path="investigation",
        ),
        st.Page(
            lambda: evaluation.render(repository),
            title="Evaluation",
            icon="📊",
            url_path="evaluation",
        ),
        st.Page(
            about.render,
            title="Architecture / About",
            icon="ℹ️",
            url_path="about",
        ),
    ]
)

with st.sidebar:
    st.caption("Phase 7 · Local portfolio dashboard")
    st.caption("All diagnoses and metrics come from the running backend.")

navigation.run()
