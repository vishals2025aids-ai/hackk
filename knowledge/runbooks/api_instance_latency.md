# API Instance Latency Runbook

## Observable pattern

One API instance has higher request latency than its peer while shared PostgreSQL and Redis telemetry remains comparatively normal. High CPU on the same instance supports CPU saturation; normal CPU with added latency suggests a different instance-local delay or runtime issue.

## Investigation

Compare API-1 and API-2 request rate, latency, error rate, CPU, and memory. Use request IDs to correlate slow API completion events with database and Redis durations. Review component-specific deployment metadata and process logs. Do not attribute shared downstream latency to one API merely because it handled a slow request.

## Recommended response

Profile or inspect the affected instance, confirm whether the issue follows deployment identity, and use approved traffic-management procedures if isolation is necessary. Do not claim a restart, rollback, or traffic shift was executed by this investigator.
