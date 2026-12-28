from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "AI Incident Response Engineer - Baseline Store"
    app_version: str = Field(default="1.0.0", validation_alias="APP_VERSION")
    deployment_id: str = Field(default="local-v1", validation_alias="DEPLOYMENT_ID")
    git_commit: str = Field(default="dev", validation_alias="GIT_COMMIT")
    environment: str = Field(default="local", validation_alias="ENVIRONMENT")
    instance_id: str = Field(default="api-local", validation_alias="INSTANCE_ID")
    component_id: str = Field(default="api-local", validation_alias="COMPONENT_ID")
    redis_component_id: str = Field(default="redis-1", validation_alias="REDIS_COMPONENT_ID")
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/incident_store",
        validation_alias="DATABASE_URL",
    )
    read_database_url_1: str | None = Field(
        default=None,
        validation_alias="READ_DATABASE_URL_1",
    )
    read_database_url_2: str | None = Field(
        default=None,
        validation_alias="READ_DATABASE_URL_2",
    )
    write_database_node_id: str = Field(
        default="db-1",
        validation_alias="WRITE_DATABASE_NODE_ID",
    )
    read_database_node_1_id: str = Field(
        default="db-2",
        validation_alias="READ_DATABASE_NODE_1_ID",
    )
    read_database_node_2_id: str = Field(
        default="db-3",
        validation_alias="READ_DATABASE_NODE_2_ID",
    )
    api_1_url: str | None = Field(default=None, validation_alias="API_1_URL")
    api_2_url: str | None = Field(default=None, validation_alias="API_2_URL")
    load_balancer_url: str = Field(
        default="http://localhost:8080",
        validation_alias="LOAD_BALANCER_URL",
    )
    topology_health_timeout_seconds: float = Field(
        default=2.0,
        validation_alias="TOPOLOGY_HEALTH_TIMEOUT_SECONDS",
        ge=0.1,
        le=10.0,
    )
    topology_api_latency_degraded_ms: float = Field(
        default=500.0,
        validation_alias="TOPOLOGY_API_LATENCY_DEGRADED_MS",
        ge=1.0,
    )
    topology_database_latency_degraded_ms: float = Field(
        default=250.0,
        validation_alias="TOPOLOGY_DATABASE_LATENCY_DEGRADED_MS",
        ge=1.0,
    )
    topology_redis_latency_degraded_ms: float = Field(
        default=100.0,
        validation_alias="TOPOLOGY_REDIS_LATENCY_DEGRADED_MS",
        ge=1.0,
    )
    topology_error_rate_degraded: float = Field(
        default=0.05,
        validation_alias="TOPOLOGY_ERROR_RATE_DEGRADED",
        ge=0.0,
        le=1.0,
    )
    topology_cpu_degraded_percent: float = Field(
        default=85.0,
        validation_alias="TOPOLOGY_CPU_DEGRADED_PERCENT",
        ge=1.0,
        le=100.0,
    )
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        validation_alias="REDIS_URL",
    )
    product_cache_ttl_seconds: int = Field(
        default=60,
        validation_alias="PRODUCT_CACHE_TTL_SECONDS",
        ge=1,
    )
    slow_database_delay_seconds: float = Field(
        default=2.5,
        validation_alias="SLOW_DATABASE_DELAY_SECONDS",
        ge=0.1,
        le=10.0,
    )
    database_failure_delay_seconds: float = Field(
        default=1.0,
        validation_alias="DATABASE_FAILURE_DELAY_SECONDS",
        ge=0.05,
        le=10.0,
    )
    redis_failure_delay_seconds: float = Field(
        default=0.5,
        validation_alias="REDIS_FAILURE_DELAY_SECONDS",
        ge=0.05,
        le=10.0,
    )
    api_failure_delay_seconds: float = Field(
        default=0.5,
        validation_alias="API_FAILURE_DELAY_SECONDS",
        ge=0.05,
        le=10.0,
    )
    traffic_request_timeout_seconds: float = Field(
        default=15.0,
        validation_alias="TRAFFIC_REQUEST_TIMEOUT_SECONDS",
        ge=1.0,
        le=60.0,
    )
    cpu_workload_iterations: int = Field(
        default=750_000,
        validation_alias="CPU_WORKLOAD_ITERATIONS",
        ge=1_000,
        le=5_000_000,
    )
    groq_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="GROQ_API_KEY",
    )
    groq_model: str = Field(
        default="qwen/qwen3.6-27b",
        validation_alias="GROQ_MODEL",
    )
    llm_provider: str = Field(default="groq", validation_alias="LLM_PROVIDER")
    baseten_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="BASETEN_API_KEY",
    )
    baseten_model: str = Field(
        default="moonshotai/Kimi-K3",
        validation_alias="BASETEN_MODEL",
    )
    baseten_base_url: str = Field(
        default="https://inference.baseten.co/v1",
        validation_alias="BASETEN_BASE_URL",
    )
    max_investigation_rounds: int = Field(
        default=8,
        validation_alias="MAX_INVESTIGATION_ROUNDS",
        ge=1,
        le=10,
    )
    llm_timeout_seconds: float = Field(
        default=30.0,
        validation_alias="LLM_TIMEOUT_SECONDS",
        ge=1.0,
        le=120.0,
    )
    auto_detection_enabled: bool = Field(
        default=True,
        validation_alias="AUTO_DETECTION_ENABLED",
    )
    auto_detection_interval_seconds: float = Field(
        default=15.0,
        validation_alias="AUTO_DETECTION_INTERVAL_SECONDS",
        ge=1.0,
        le=300.0,
    )
    auto_investigation_enabled: bool = Field(
        default=False,
        validation_alias="AUTO_INVESTIGATION_ENABLED",
    )
    auto_investigation_cooldown_seconds: float = Field(
        default=60.0,
        validation_alias="AUTO_INVESTIGATION_COOLDOWN_SECONDS",
        ge=0.0,
        le=3600.0,
    )
    prometheus_url: str = Field(
        default="http://localhost:9090",
        validation_alias="PROMETHEUS_URL",
    )
    prometheus_query_timeout_seconds: float = Field(
        default=3.0,
        validation_alias="PROMETHEUS_QUERY_TIMEOUT_SECONDS",
        ge=0.5,
        le=15.0,
    )
    rag_enabled: bool = Field(default=True, validation_alias="RAG_ENABLED")
    rag_top_k: int = Field(default=5, validation_alias="RAG_TOP_K", ge=1, le=10)
    rag_max_content_chars: int = Field(
        default=1_200,
        validation_alias="RAG_MAX_CONTENT_CHARS",
        ge=200,
        le=4_000,
    )
    rag_chunk_size_chars: int = Field(
        default=900,
        validation_alias="RAG_CHUNK_SIZE_CHARS",
        ge=200,
        le=4_000,
    )
    knowledge_directory: Path = Field(
        default=Path("knowledge"),
        validation_alias="KNOWLEDGE_DIRECTORY",
    )
    embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        validation_alias="EMBEDDING_MODEL",
        min_length=1,
    )
    embedding_dimension: int = Field(
        default=384,
        validation_alias="EMBEDDING_DIMENSION",
        ge=1,
        le=2_000,
    )


settings = Settings()
