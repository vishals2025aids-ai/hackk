# Distributed Evaluation Summary

## Scope

These are actual results from paired four-scenario Phase E smoke runs recorded on 2026-08-08. Both modes ran the same hidden cases: DB-2 high latency, Redis-1 connection failure, API-1 CPU saturation, and a healthy unknown case. This validates the distributed evaluation pipeline; four cases are not a statistically conclusive model benchmark.

| Metric | RAG OFF | RAG ON |
| --- | ---: | ---: |
| Executed scenarios | 4 | 4 |
| Component identification accuracy | 25.00% | 50.00% |
| Failure-type accuracy | 25.00% | 50.00% |
| Full diagnosis accuracy | 25.00% | 50.00% |
| Unknown accuracy | 0.00% | 0.00% |
| False-positive concrete diagnoses | 0 | 0 |
| Recommendation score | 8.33% | 33.33% |
| Average investigation latency | 42,448.642 ms | 74,686.263 ms |
| p95 investigation latency | 51,723.401 ms | 95,633.547 ms |
| Average recorded tool calls | 10.25 | 6.25 |
| Average recorded tokens | 45,029.00 | 31,337.50 |
| Execution errors | 2 | 2 |
| Contaminated scenarios | 0 | 0 |
| Estimated cost | Unavailable | Unavailable |

Provider pricing was not configured, so cost is correctly unavailable. Tool and token averages include the statistics returned by completed investigations; failed HTTP investigations cannot return final investigator statistics and therefore contribute zero recorded calls and unavailable tokens.

## Scenario Outcomes

| Scenario | RAG OFF | RAG ON |
| --- | --- | --- |
| `db2_latency_001` | Correct: `db-2 + high_latency`, confidence 0.90 | Correct: `db-2 + high_latency`, confidence 0.90 |
| `redis_connection_001` | Execution error after reaching the bounded investigation-round limit | Correct: `redis-1 + connection_failure`, confidence 0.90 |
| `api1_cpu_001` | Completed but incorrect: `db-2 + high_latency`, confidence 0.70 | Execution error after reaching the bounded investigation-round limit |
| `healthy_001` | Execution error after reaching the bounded investigation-round limit | Execution error after reaching the bounded investigation-round limit |

The unknown accuracy is zero because neither healthy investigation produced a completed structured diagnosis. These are execution errors, not false-positive concrete diagnoses, so the false-positive count remains zero.

## RAG OFF vs RAG ON

In this small measured sample, RAG ON improved component, failure-type, and full diagnosis accuracy from 25% to 50% by correctly completing the Redis case. It also increased average investigation latency by about 32.2 seconds and recommendation coverage from 8.33% to 33.33%. This sample does not establish that RAG generally improves diagnosis quality.

## Resume-Safe Statements

- RAG OFF: “Evaluated the AI investigator across 4 controlled distributed incident scenarios, achieving 25.0% component identification accuracy and 25.0% full root-cause diagnosis accuracy.”
- RAG ON: “Evaluated the AI investigator across 4 controlled distributed incident scenarios, achieving 50.0% component identification accuracy and 50.0% full root-cause diagnosis accuracy.”

These statements use measured smoke results only. A full 30-scenario run is required before presenting broader benchmark claims.

## Reproducing and Extending

```bash
docker compose exec -e EVAL_RAG_ENABLED=false api-1 python -m evaluation.run --smoke
docker compose exec -e EVAL_RAG_ENABLED=true api-1 python -m evaluation.run --smoke
python -m evaluation.compare evaluation/results/<rag-off-run> evaluation/results/<rag-on-run>

# Explicit paid full benchmark; never invoked by tests or CI.
docker compose exec -e EVAL_RAG_ENABLED=true api-1 python -m evaluation.run --full
```
