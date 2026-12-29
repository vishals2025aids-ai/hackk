# AI Incident Response Engineer

An AI-assisted incident investigation lab for distributed systems.

The system lets you inject controlled failures into running services, generate real application traffic, observe how the failure propagates through metrics and logs, and ask an LLM to determine what went wrong.

The LLM is **not told which failure was injected**. It investigates the system through read-only observability tools and retrieves relevant operational runbooks using RAG.

The project then compares the diagnosis against the known injected failure, making the AI's incident investigation performance measurable.

## What It Does

A typical experiment looks like this:

```text
Inject Failure
      ↓
Generate Traffic
      ↓
Failure Propagates
      ↓
Collect Metrics + Logs
      ↓
LLM Investigates
      ↓
Retrieve Relevant Runbooks
      ↓
Predict Root Cause
      ↓
Compare With Known Failure
```

For example, you can introduce latency into a database node and generate orders traffic.

The resulting database latency propagates into API request latency and becomes visible through Prometheus metrics and application logs.

The AI receives an alert such as:

```text
Orders requests are experiencing intermittent high latency.
Investigate.
```

It must determine which component is responsible and what type of failure occurred.

## Architecture

```mermaid
flowchart TD
    User --> UI[Streamlit Dashboard]

    UI --> LB[Nginx Load Balancer]

    LB --> API1[FastAPI API-1]
    LB --> API2[FastAPI API-2]

    API1 --> Redis[(Redis)]
    API2 --> Redis

    API1 --> DB1[(DB-1)]
    API1 --> DB2[(DB-2)]
    API1 --> DB3[(DB-3)]

    API2 --> DB1
    API2 --> DB2
    API2 --> DB3

    Prometheus --> API1
    Prometheus --> API2

    API1 --> Investigator[AI Investigator]
    API2 --> Investigator

    Investigator --> Metrics[Metrics]
    Investigator --> Logs[Logs]
    Investigator --> Trace[Request Trace]
    Investigator --> Topology[Topology]
    Investigator --> Runbooks[RAG Runbooks]

    Investigator --> LLM[LLM via Groq]
```

The environment runs locally using Docker Compose.

Nginx distributes traffic between independently observable FastAPI instances. The application uses Redis as a shared cache and multiple PostgreSQL nodes for database operations.

Prometheus collects component-level telemetry used by both the dashboard and AI investigator.

## Architecture Playground

The Streamlit dashboard provides an interactive view of the running architecture.

From the playground you can:

- inspect component health
- inspect component-specific metrics
- view dependencies between services
- inject supported failures
- generate application traffic
- observe failure propagation
- launch AI investigations
- run automated evaluation scenarios

The topology is exposed by the backend rather than being independently hard-coded into the UI.

## Failure Injection

Failures can be introduced into individual components.

| Component        | Supported Failures               |
| ---------------- | -------------------------------- |
| PostgreSQL nodes | High Latency, Connection Failure |
| Redis            | High Latency, Connection Failure |
| API instances    | CPU Saturation, High Latency     |
| Load Balancer    | Backend Failure                  |

Failure injection is available only in the local simulation environment.

Traffic generation is also bounded and always targets the configured Nginx entrypoint.

This allows incidents to affect actual application behavior rather than returning hard-coded failure responses.

For example:

```text
DB-2 High Latency
       ↓
Orders Query Slows
       ↓
API Request Latency Increases
       ↓
Prometheus Records Elevated Latency
       ↓
AI Investigates
```

## Observability

The system generates telemetry from the running services.

### Metrics

Prometheus collects metrics including:

- request latency
- request rate
- error rate
- database query latency
- database query count
- Redis operations
- Redis errors
- process CPU usage

Component labels allow the investigator to compare peer services.

For example:

```text
DB-1 latency: normal
DB-2 latency: elevated
DB-3 latency: normal
```

That comparison provides stronger evidence than simply observing that the orders API is slow.

### Logs

Services produce structured application logs containing component and request identifiers.

Database events identify the database node involved, while Redis events identify cache operations.

### Request Correlation

Request IDs allow the investigator to follow related application, database, and Redis events for an individual request.

The project uses lightweight structured-event correlation rather than a full OpenTelemetry tracing backend.

## AI Investigation

The LLM investigates incidents using a bounded set of read-only tools.

It can inspect:

- system topology
- component health
- component metrics
- peer component comparisons
- recent application logs
- correlated request events
- deployment information
- operational runbooks

The model cannot execute arbitrary SQL, PromQL, shell commands, filesystem operations, or remediation actions.

A typical investigation might look conceptually like:

```text
Alert
  ↓
Inspect Topology
  ↓
Check API Health
  ↓
Compare Database Metrics
  ↓
DB-2 Appears Abnormal
  ↓
Inspect DB-2 Logs
  ↓
Retrieve Database Latency Runbook
  ↓
Return Diagnosis
```

The final response contains:

```json
{
  "affected_component": "db-2",
  "failure_type": "high_latency",
  "confidence": 0.91,
  "impacted_components": ["api-1", "api-2"],
  "recommended_actions": ["Inspect DB-2 query and resource activity."]
}
```

## RAG and Operational Runbooks

RAG is used for **operational knowledge**, not live system state.

The project contains approved troubleshooting runbooks covering common failure patterns.

When investigating an incident, the AI can retrieve relevant sections such as:

```text
PostgreSQL High Latency

Symptoms:
- elevated query duration
- increased upstream request latency

Investigation:
- compare database nodes
- inspect query activity
- check connection health

Recommended actions:
- inspect expensive queries
- inspect database resource pressure
```

This creates an important separation:

```text
Prometheus + Logs + Request Events
            ↓
       WHAT is happening

Runbooks via RAG
            ↓
       HOW to investigate
```

The AI combines both to produce its diagnosis.

Runbooks never contain the currently injected failure.

## Ground Truth Evaluation

Because the system controls failure injection, it knows the actual cause of every test incident.

That information is kept separate from the AI investigator.

```text
Evaluation Runner

Known Failure:
DB-2 + High Latency
        │
        │ hidden
        ▼

LLM Investigator
        │
        ├── Metrics
        ├── Logs
        ├── Request Events
        ├── Topology
        └── Runbooks
        │
        ▼
Prediction:
DB-2 + High Latency
        │
        ▼
Compare With Ground Truth
```

This allows incident diagnosis to be evaluated rather than judged manually.

## Evaluation

The benchmark contains **30 controlled scenarios** covering component failures, failure types, healthy behavior, and ambiguous alerts.

Three primary measurements are produced:

**Component Identification**

Did the AI identify the correct failing component?

**Failure Classification**

Did the AI identify what was wrong with that component?

**Full Diagnosis**

Were both the component and failure type correct?

Healthy and ambiguous scenarios expect the investigator to return `unknown` when there is not enough evidence for a reliable diagnosis.

The evaluation also records:

- investigation latency
- confidence
- tool usage
- token consumption
- recommendation coverage
- false positives
- RAG ON vs. RAG OFF performance

Evaluation results are written to CSV, JSON, and Markdown reports.

## Automated Simulation Runner

The evaluation process can run scenarios sequentially:

```text
Verify System Health
        ↓
Inject Failure
        ↓
Generate Traffic
        ↓
Collect Telemetry
        ↓
Run AI Investigation
        ↓
Score Diagnosis
        ↓
Clear Failure
        ↓
Verify Recovery
        ↓
Next Scenario
```

If the environment fails to recover correctly, the run is stopped to prevent one incident from contaminating later scenarios.

## Synthetic Incidents, Real Telemetry

The incidents themselves are intentionally simulated.

No production customer data is used.

However, once a failure is injected, the resulting behavior comes from the running system:

- real HTTP requests
- real PostgreSQL queries
- real Redis interactions
- actual application failures
- structured application logs
- Prometheus metrics

The AI therefore investigates the **observable consequences of controlled failures**, rather than receiving hard-coded evaluation responses.

## LLM Configuration

The application supports Groq-backed LLM investigations.

For public demos, users can provide their own API key through the Streamlit interface.

### Bring Your Own API Key

1. Open the Streamlit dashboard.
2. Open **LLM Configuration**.
3. Select Groq.
4. Enter your API key.
5. Select the model.
6. Test the connection.
7. Run an investigation or simulation.

> **Privacy:** AI Incident Lab does not store, persist, log, cache, or save user-provided API keys. Credentials are retained only in volatile memory for the active session and are used only for LLM provider requests.

For public deployments:

```env
BYOK_ONLY=true
```

This prevents investigations from falling back to a server-configured API key.

For private/local development:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
BYOK_ONLY=false
```

## Tech Stack

| Area           | Technologies                                                   |
| -------------- | -------------------------------------------------------------- |
| Backend        | Python 3.12, FastAPI, SQLAlchemy, Pydantic                     |
| AI             | `openai/gpt-oss-120b` via Groq, direct tool calling, RAG, sentence-transformers |
| Data           | PostgreSQL, pgvector, Redis                                    |
| Observability  | Prometheus, structured logging, request correlation            |
| Infrastructure | Docker Compose, Nginx                                          |
| UI             | Streamlit                                                      |
| Testing        | Pytest, custom evaluation runner                               |
| CI/CD          | GitHub Actions, Ruff, pre-commit                               |

## Running Locally

Requirements:

- Git
- Docker
- Docker Compose v2
- Groq API key for AI investigations

Clone the repository:

```bash
git clone <repository-url>
cd ai-incident-lab-master
cp .env.example .env
```

Configure the LLM:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
BYOK_ONLY=false
```

Start the environment:

```bash
docker compose up --build -d
docker compose run --rm api-1 python -m app.rag.ingest
```

Open:

```text
Streamlit:  http://localhost:8501
API:        http://localhost:8080
Swagger:    http://localhost:8080/docs
Prometheus: http://localhost:9090
```

## Running the Evaluation

Run the four-scenario smoke test:

```bash
docker compose exec -e EVAL_RAG_ENABLED=true \
  api-1 python -m evaluation.run --smoke
```

Run the full 30-scenario benchmark:

```bash
docker compose exec -e EVAL_RAG_ENABLED=true \
  api-1 python -m evaluation.run --full
```

Compare RAG OFF and RAG ON runs:

```bash
python -m evaluation.compare \
  evaluation/results/<rag-off-run> \
  evaluation/results/<rag-on-run>
```

Automated tests and CI use mocked LLM responses and do not make paid provider calls.

## Project Structure

```text
app/          Backend, incidents, observability, AI and RAG
ui/           Streamlit dashboard
knowledge/    Operational runbooks
evaluation/   Scenarios, scoring and reports
tests/        Automated tests
prometheus/   Prometheus configuration
nginx/        Load-balancer configuration
docs/         Detailed documentation
.github/      CI workflows
```

## Limitations

This is an engineering simulation and evaluation environment, not a production incident-management platform.

The current version intentionally uses a bounded topology and failure set. Database nodes simulate distributed routing but do not implement PostgreSQL replication or automatic failover.

Request tracing uses application-level event correlation rather than OpenTelemetry, and the AI recommends actions but does not execute remediation.

Evaluation results may vary between model runs and should be interpreted as performance within this controlled environment.

## Future Work

- OpenTelemetry tracing
- larger and dynamic service topologies
- additional incident classes
- additional observability integrations
- multi-model evaluation
- larger runbook corpus
- confidence calibration
- human-approved remediation workflows


---

## Automatic Incident Detection & Lifecycle

- **Background Detector (`app/incidents/detector.py`):** Polls `get_topology()` every `AUTO_DETECTION_INTERVAL_SECONDS` (default `15s`) when `AUTO_DETECTION_ENABLED=true`, detecting `healthy -> degraded` and `healthy -> unhealthy` transitions across API, PostgreSQL, and Redis nodes.
- **Redis Persistence & Deduplication:** Incidents are stored in Redis (`detected_incidents:records` + `detected_incidents:order`) so they are shared across `api-1` and `api-2` and survive API restarts. Atomic `SET NX` locks prevent duplicate open incidents for the same ongoing anomaly.
- **Lifecycle Endpoints:**
  - `GET /incidents/detected` — List auto-detected incidents.
  - `POST /incidents/detected/{incident_id}/resolve` — Mark an incident resolved and clear its open-incident lock.

## Human Approval Package & Safety

- Every completed AI investigation generates a structured `HumanApprovalPackage` (`app/ai/schemas.py`) containing `incident_id`, `root_cause`, `failure_type`, `affected_component`, `confidence`, `evidence`, `impacted_components`, `recommended_actions`, `risks`, `potential_impact`, `validation_steps`, `rollback_plan`, `requires_human_approval=True`, and `approval_status="pending"`.
- **No Automatic Remediation:** All investigation and monitoring tools are strictly read-only. No automated restarts, failovers, or database changes are executed without explicit human approval.

## Verified Test Results

- **Focused Unit & Regression Suite** (`pytest tests/test_groq_final_synthesis.py tests/test_compare_components.py tests/test_human_approval_package.py tests/test_incident_detector.py -v`): **11 passed**.
- **End-to-End `slow_database` Verification:** Automatic detector created an open `db-2` (`high_latency`) incident in Redis, and `POST /ai/investigate` identified `db-2` (`slow_database`, confidence `0.85`) with `api-1` and `api-2` as impacted components.

## Limitations & Future Scope

- `AUTO_INVESTIGATION_ENABLED` defaults to `false` to conserve Groq TPM quota during idle periods.
- Approval actions in the UI currently display the pending `HumanApprovalPackage`; executing approved remediation playbooks is planned for future work.
