# 0019 — structlog, Prometheus and OpenTelemetry

- Status: Accepted
- Date: 2026-12-04

## Context

One change can cross processes and hours: polled by a worker, planned, retried five times by different
workers, then delivered. Operators need to answer: is work stuck? Which destination is failing? What
happened to this one change? Logs alone can't answer latency or queue-health questions efficiently,
and unbounded metric labels (raw paths, record ids) would overwhelm Prometheus.

## Decision

**Logs**: structlog
- JSON by default (`SYNITREE_LOG_FORMAT=console` for local development).
- Context travels in **contextvars**: `request_id` (from a validated `X-Request-ID` or generated), and
  later `tenant_id`, `sync_pair_id` and `trace_id`, merged onto every line.
- Third-party stdlib loggers (uvicorn, alembic, psycopg) are routed through the same formatter, so
  every line has one format.
- Our access log replaces uvicorn's, with route template, status and duration. Probe traffic on the
  admin listener is measured but not logged.
- Secrets never reach logs: config types redact, and credentials are never bound to loggers.

**Metrics**: prometheus-client, served at `/metrics` on the admin listener
- A registry per process, created in the composition root (testable without global state).
- **Bounded labels only**: HTTP routes are templates (`/v1/tenants/{tenant_id}`), with unmatched paths
  labelled `unmatched`; methods outside a fixed set become `OTHER`. Never tenant or record ids.
- Planned data-plane metrics: outbox depth by state, claim latency, delivery outcomes by connector type,
  lease losses, echo drops by layer, egress blocks.

**Traces**: OpenTelemetry SDK with OTLP export, arriving in M5
- Spans for API requests, polls, planning and each delivery attempt.
- The planner stores **W3C trace context on each outbox row**, so delivery spans, possibly hours later
  and in another process, join the original trace.

## Consequences

Positive:
- Vendor-neutral, industry-standard signals that work with Grafana, Tempo, Jaeger or a SaaS.
- Correlated logs and metrics from day one; one trace per change once traces land.
- Cardinality is controlled by design, not by hoping.

Negative:
- OpenTelemetry adds a sizeable dependency tree, deferred to M5 deliberately so M0 stays lean.
- Trace context per outbox row costs a few dozen bytes each.
- Two metric styles if OTel metrics are adopted later; Prometheus stays the primary for now.

## Alternatives considered

| Alternative | Why not |
|---|---|
| stdlib `logging` with JSON formatter | Possible, but contextvars binding and processors are clumsier |
| loguru | Pleasant, but less suited to structured, processor-based pipelines and stdlib interop |
| OTel for metrics too | Prometheus client is simpler and ubiquitous; can bridge later |
| Vendor SDKs (Datadog, New Relic) | Lock-in |
