# 2–3 Minute Interview Demo Script

## Opening

“Incident responders usually have to correlate logs, metrics, dependency health, deployment history, and runbooks under time pressure. This project asks whether an LLM can perform that first investigation reliably—and adds an evaluation framework so I can measure the answer instead of relying on a convincing demo.”

## Healthy System

Open `http://localhost:8501` on **Overview**.

“This is a real local distributed stack: Nginx balances two FastAPI instances, both share Redis-1, and a small router sends writes to DB-1 and reads across DB-2 and DB-3. Prometheus scrapes each API separately. The cards come from backend health and deployment APIs, and the charts use fixed Prometheus queries.”

## Inject Incident

Open **Incident Lab** and enable **Slow Database**.

“The controls exist only in the local environment. This incident adds bounded latency to the orders path with a real PostgreSQL `pg_sleep`; it does not replace the database response with fake telemetry.”

“In Phase A, incident state is still process-local. Component-targeted distributed incident control is intentionally deferred, so load-balanced traffic may show partial degradation.”

## Generate Traffic

Click **Generate Orders Traffic** and wait for at least one Prometheus scrape.

“These are real HTTP calls through FastAPI and SQLAlchemy. The resulting request and query durations appear in structured logs and Prometheus.”

Refresh **Overview** and point to the HTTP and database latency change.

## AI Investigation

Open **AI Investigation** and submit:

> Orders API latency has increased significantly. Investigate.

“The request contains only this alert. The model is not told which incident I enabled.”

## Diagnosis

Once the result appears:

“The investigator used bounded read-only tools to check health, metrics, recent logs, deployment metadata, and—when RAG is enabled—approved runbooks. Here is the telemetry evidence, its root-cause classification, and its recommended actions. The runbook provides operational context, but telemetry must support the diagnosis. These actions were not executed; there is no autonomous remediation.”

Expand **Investigation Trace**.

“This trace shows observable tool actions, not hidden chain of thought or raw prompts.”

Disable **Slow Database** before continuing.

## Evaluation

Open **Evaluation**.

“The model is evaluated against labeled known-incident, healthy, and ambiguous scenarios. Ground truth lives only in the evaluator. I measure exact root-cause accuracy, unknown behavior, recommendations, latency, tools, tokens, a confusion matrix, and every failed investigation.”

Show the RAG comparison.

“The recorded four-scenario smoke benchmark had equal diagnosis accuracy in both modes. RAG improved measured recommendation coverage, while using more time, tools, and tokens. I report that tradeoff rather than claiming RAG automatically improves everything.”

## Closing

“The point of this project is not only building an AI agent. It is creating a reproducible framework for determining whether an AI investigator is reliable, where it fails, and what additional evidence it needs.”

## Before the Demo

- Confirm all five services are running with `docker compose ps`.
- Confirm all incident states are inactive.
- Ingest runbooks before demonstrating RAG.
- Open the dashboard once to warm the UI.
- Keep `docker compose logs -f api-1 api-2 nginx` available as an optional technical view.
- Disable every incident after the demo.
