# Load Balancer Backend Failure Runbook

## Observable pattern

The load balancer continues serving traffic but one backend path produces errors and successful responses concentrate on the other API instance. Database and Redis nodes may remain healthy. Retries can preserve client success while backend error telemetry rises.

## Investigation

Compare API-1 and API-2 availability, request counts, and errors. Inspect load-balancer request rate, upstream latency, and backend errors. Correlate rejected backend requests with API logs and verify shared dependencies are not the common failure source. A backend error alone does not prove the load balancer is the root cause; distinguish routing behavior from an independently unhealthy API process.

## Recommended response

Confirm the failing backend path and use approved load-balancer or service recovery procedures. Maintain capacity on healthy backends, investigate why the backend rejects traffic, and verify balanced successful routing after recovery.
