# API Latency Troubleshooting Guide

Start with scope: identify affected routes, status codes, start time, and whether latency is isolated or broad. Compare HTTP duration with database timing, Redis timing and errors, process CPU and memory, and deployment metadata over the same window.

Use request IDs to correlate slow request completion with dependency events. A downstream duration that accounts for most request time is a useful lead, but correlation across several requests is stronger than one outlier. If no component signal explains latency, keep the cause unknown and collect a longer window.

Stabilization should be reversible and evidence-driven. Confirm recovery in both user-visible latency and the suspected component signal.
