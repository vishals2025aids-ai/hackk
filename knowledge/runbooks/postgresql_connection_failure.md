# PostgreSQL Node Connection Failure Runbook

## Observable pattern

A single PostgreSQL node may show failed availability probes, rising query error counts, and `database_query_failed` events while its sibling nodes remain reachable. Requests routed to that node may fail or be retried, so intermittent API errors can occur instead of a total database outage.

## Investigation

Compare DB-1, DB-2, and DB-3 health, query errors, query rate, and latency over the same window. Correlate database failure events with request IDs and the API instance that handled each request. Check connectivity, PostgreSQL readiness, connection limits, and node logs outside this application. Do not classify the whole database layer as unavailable when only one node has evidence of failure.

## Recommended response

Confirm the node and network failure, protect write safety, and consider routing reads away from a failed read node through an approved operational process. Restore connectivity before returning traffic and verify error counts stop increasing. This runbook is guidance; a title match is not evidence that a connection failure occurred.
