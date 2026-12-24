# Slow Database Runbook

## Symptoms

Database-backed endpoints have elevated latency while requests may still succeed. SQL duration histograms rise with HTTP latency. Connection timeouts or pool pressure may appear under heavier load, while Redis and process CPU can remain normal.

## Common causes

Look for expensive queries, missing indexes, lock contention, exhausted connections, resource pressure on PostgreSQL, or a recent schema or query change. Network latency can resemble a slow query and should be separated with database-side timing.

## Investigation

Compare endpoint latency with `db_query_duration_seconds`, database error counts, pool checkout levels, and recent deployment metadata. Correlate slow `db_query_completed` events with affected request IDs. Inspect PostgreSQL activity, locks, and query plans outside this diagnostic application when available.

## Remediation

Cancel or optimize confirmed expensive queries, add a justified index, remove lock contention, restore pool capacity, or roll back the responsible query change. Reduce load only as a temporary stabilizing measure.

## Avoid premature conclusions

A slow endpoint alone does not prove PostgreSQL is responsible. Confirm database timing rises with request latency and compare Redis, CPU, downstream dependencies, and deployment signals before assigning root cause.
