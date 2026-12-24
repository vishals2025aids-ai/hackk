# Redis Failure Runbook

## Symptoms

Typical evidence includes Redis connection refused, timeout, or unavailable errors; rising `redis_errors_total`; missing cache hits; and repeated cache misses. Product reads may continue through a PostgreSQL fallback, so HTTP 200 responses do not prove Redis is healthy.

## Impact pattern

Fallback protects availability but increases PostgreSQL query volume and often raises product endpoint latency. Health checks may report Redis unhealthy. A fallback event paired with Redis operation failures is stronger evidence than cache misses alone.

## Investigation

Check Redis health, operation error metrics, cache hit and miss rates, and `redis_operation_failed` logs. Confirm `redis_fallback_to_database` activity and compare database query rate with the normal cached path. Check network reachability and Redis server logs outside the application if available.

## Remediation

Restore Redis connectivity or service health, verify credentials and DNS without exposing secrets, and confirm cache operations recover. Watch PostgreSQL load during the outage. Allow the cache to warm gradually after restoration.

Do not infer a Redis outage from one cache miss: expiration and cold starts produce legitimate misses without connection errors.
