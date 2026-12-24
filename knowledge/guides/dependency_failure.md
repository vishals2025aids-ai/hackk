# Dependency Failure Investigation Guide

Dependency failures usually produce health degradation, bounded connection or timeout errors, and application behavior determined by fallback policy. Establish which dependency failed, whether calls fail or merely slow down, and which endpoints depend on it.

Inspect dependency-specific errors, operation duration, request correlation IDs, and fallback events. A fallback may preserve successful HTTP responses while shifting load to another component. Separate primary dependency evidence from secondary load effects.

Restore reachability and validate configuration without logging credentials. After recovery, confirm error counters stop increasing, latency returns to baseline, and fallback traffic subsides.
