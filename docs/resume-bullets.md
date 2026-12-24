# Resume Bullets

Use only the version that best fits the role. The measured figures below are explicitly from a recorded four-scenario smoke benchmark, not a production workload or full benchmark.

## Concise

- Built an AI incident investigation system using FastAPI, Prometheus, PostgreSQL, Redis, Groq tool calling, and pgvector RAG to diagnose controlled production-like failures from real service telemetry.
- Designed a hidden-ground-truth evaluation framework measuring root-cause accuracy, unknown behavior, latency, tool usage, recommendation coverage, token usage, confusion matrices, and RAG impact.

## Technical

- Implemented a provider-neutral, bounded tool-calling loop with Pydantic-validated schemas and read-only tools for service health, fixed Prometheus queries, structured logs, deployment metadata, and runbook retrieval.
- Created reproducible `slow_database`, `redis_failure`, and `cpu_saturation` simulations that generate real FastAPI, SQLAlchemy, PostgreSQL, Redis, logging, and metrics behavior while keeping incident state hidden from the investigator.
- Built a pgvector-backed RAG pipeline with local sentence-transformer embeddings, idempotent Markdown ingestion, exact cosine retrieval, and paired RAG OFF/ON evaluation reports.

## Impact-Oriented

- Built an evaluation-first AI operations portfolio system with 25 labeled scenario definitions and automated CSV, JSON, Markdown, failure-analysis, and confusion-matrix reporting.
- Achieved 75% root-cause accuracy and 100% unknown accuracy in both modes of a recorded paired four-scenario smoke benchmark; transparently identified CPU saturation as the missed category.
- Increased deterministic recommendation coverage from 8.33% without RAG to 58.34% with RAG in the recorded smoke run, while measuring the associated latency increase from 1,638 ms to 11,915 ms and avoiding claims beyond the small sample.
