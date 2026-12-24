# Redis High Latency Runbook

## Observable pattern

Redis remains reachable but operation duration rises. Product request latency may increase, while errors can remain low and cache hits continue. This differs from connection failure, which produces explicit Redis errors and PostgreSQL fallback activity.

## Investigation

Compare Redis operation latency, errors, cache hits, and cache misses in the same window. Correlate slow Redis events with product request IDs. Check server CPU, memory pressure, slow commands, network delay, and persistence activity outside this application. Compare database query activity to determine whether fallback is also occurring.

## Recommended response

Identify the slow command or resource constraint, reduce avoidable cache load, and restore normal Redis latency using an approved operational change. Validate recovery with operation latency and product endpoint latency. Latency without corresponding Redis telemetry is not proof of a Redis root cause.
