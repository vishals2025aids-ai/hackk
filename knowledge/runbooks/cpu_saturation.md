# CPU Saturation Runbook

## Symptoms

Sustained process CPU growth is accompanied by broad API latency, scheduling delay, and reduced throughput. Multiple endpoints can degrade together even when PostgreSQL query duration and Redis operation latency remain comparatively healthy.

## Distinguishing CPU from database latency

CPU saturation affects work that does not use PostgreSQL as well as database-backed requests. A database incident instead shows SQL duration moving with the affected endpoint. Compare process CPU rate, HTTP latency across routes, database duration, Redis errors, and memory pressure over the same time window.

## Investigation

Check process CPU metrics and request duration by endpoint. Identify expensive request paths and correlate their timestamps with general latency. Confirm the database has normal query duration and error rate and Redis remains reachable. Use a profiler outside this application if code-level attribution is required.

## Remediation

Stop or rate-limit confirmed expensive workloads, reduce concurrency to a stable level, optimize the hot code path, and add bounded capacity only after understanding demand. Verify CPU and latency recover together.

A latency spike without sustained CPU evidence is not enough to conclude saturation.
