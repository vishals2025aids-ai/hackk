from prometheus_client import Counter, Gauge, Histogram

from app.core.config import settings

COMPONENT_INFO = Gauge(
    "application_component_info",
    "Static identity for the application process.",
    ["component_id", "instance_id"],
)
COMPONENT_INFO.labels(
    component_id=settings.component_id,
    instance_id=settings.instance_id,
).set(1)

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests processed.",
    ["component_id", "method", "endpoint", "status_code"],
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ["component_id", "method", "endpoint", "status_code"],
)

DB_QUERIES_TOTAL = Counter(
    "db_queries_total",
    "Total SQL statements attempted.",
    ["component_id", "database_node", "operation"],
)
DB_QUERY_DURATION_SECONDS = Histogram(
    "db_query_duration_seconds",
    "SQL statement duration in seconds.",
    ["component_id", "database_node", "operation"],
)
DB_QUERY_ERRORS_TOTAL = Counter(
    "db_query_errors_total",
    "Total failed SQL statements.",
    ["component_id", "database_node", "operation"],
)
DB_POOL_SIZE = Gauge(
    "db_pool_size",
    "Configured SQLAlchemy connection pool size.",
    ["component_id", "database_node"],
)
DB_POOL_CHECKED_OUT = Gauge(
    "db_pool_checked_out_connections",
    "SQLAlchemy connections currently checked out.",
    ["component_id", "database_node"],
)
DB_POOL_OVERFLOW = Gauge(
    "db_pool_overflow_connections",
    "SQLAlchemy connection pool overflow count.",
    ["component_id", "database_node"],
)

REDIS_OPERATIONS_TOTAL = Counter(
    "redis_operations_total",
    "Total Redis operations attempted.",
    ["component_id", "redis_node", "operation"],
)
REDIS_OPERATION_DURATION_SECONDS = Histogram(
    "redis_operation_duration_seconds",
    "Redis operation duration in seconds.",
    ["component_id", "redis_node", "operation"],
)
REDIS_CACHE_HITS_TOTAL = Counter(
    "redis_cache_hits_total",
    "Total Redis cache hits.",
    ["component_id", "redis_node", "cache"],
)
REDIS_CACHE_MISSES_TOTAL = Counter(
    "redis_cache_misses_total",
    "Total Redis cache misses.",
    ["component_id", "redis_node", "cache"],
)
REDIS_ERRORS_TOTAL = Counter(
    "redis_errors_total",
    "Total failed Redis operations.",
    ["component_id", "redis_node", "operation"],
)

INCIDENT_INJECTIONS_TOTAL = Counter(
    "incident_injections_total",
    "Total controlled incident injections.",
    ["component_id", "failure_type"],
)
INCIDENT_ACTIVE = Gauge(
    "incident_active",
    "Whether a controlled incident is currently enabled.",
    ["component_id", "failure_type"],
)

API_CPU_WORKLOAD_TOTAL = Counter(
    "api_cpu_workload_total",
    "Total bounded CPU workload executions.",
    ["component_id", "instance_id"],
)

AI_INVESTIGATIONS_TOTAL = Counter(
    "ai_investigations_total",
    "Total AI investigations started.",
)
AI_INVESTIGATION_DURATION_SECONDS = Histogram(
    "ai_investigation_duration_seconds",
    "AI investigation duration in seconds.",
)
AI_TOOL_CALLS_TOTAL = Counter(
    "ai_tool_calls_total",
    "Total AI observability tool calls.",
    ["tool_name"],
)
AI_INVESTIGATION_ERRORS_TOTAL = Counter(
    "ai_investigation_errors_total",
    "Total failed AI investigations.",
)
AI_INPUT_TOKENS_TOTAL = Counter(
    "ai_input_tokens_total",
    "Input tokens reported by the LLM provider.",
)
AI_OUTPUT_TOKENS_TOTAL = Counter(
    "ai_output_tokens_total",
    "Output tokens reported by the LLM provider.",
)
AI_DIAGNOSES_TOTAL = Counter(
    "ai_diagnoses_total",
    "Validated distributed diagnoses returned by the investigator.",
    ["affected_component", "failure_type", "model"],
)
AI_DIAGNOSIS_CONFIDENCE = Histogram(
    "ai_diagnosis_confidence",
    "Model-reported diagnosis confidence, recorded as an uncalibrated score.",
    ["affected_component", "failure_type", "model"],
    buckets=(0.1, 0.25, 0.5, 0.75, 0.9, 1.0),
)

RAG_SEARCHES_TOTAL = Counter(
    "rag_searches_total",
    "Total runbook vector searches attempted.",
)
RAG_SEARCH_DURATION_SECONDS = Histogram(
    "rag_search_duration_seconds",
    "Runbook vector search duration in seconds.",
)
RAG_RESULTS_RETURNED_TOTAL = Counter(
    "rag_results_returned_total",
    "Total bounded runbook chunks returned by searches.",
)
EMBEDDING_REQUESTS_TOTAL = Counter(
    "embedding_requests_total",
    "Total local embedding batches requested.",
    ["operation"],
)
