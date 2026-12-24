# Distributed Request Latency Investigation Runbook

## Investigation sequence

Start with topology and identify the dependencies used by the slow endpoint. Compare peer API instances and peer database nodes before narrowing. Use component metrics to locate where duration increased, then correlate a representative request ID through API, PostgreSQL, and Redis events. Check deployment metadata only after runtime signals identify a plausible component.

## Evidence hierarchy

Direct component metrics and correlated errors are stronger than alert wording. A request trace is stronger than unrelated log events. A runbook match provides guidance but never proves a diagnosis. When multiple components are abnormal, distinguish the earliest likely cause from downstream symptoms and lower confidence.

## Unknown handling

Return an unknown component and failure type when the window has too little traffic, peer comparisons are inconclusive, or telemetry conflicts. Recommend specific additional observations rather than forcing a root cause.
