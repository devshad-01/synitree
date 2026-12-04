# 11 — Observability

Status: Implemented (M0) for structured logs and HTTP metrics; Design — tracing, data-plane metrics, dashboards and SLOs land in M5

The questions operators need answered: *is work flowing, which destinations are failing, how far behind is each tenant, and what happened to this one change?* See [ADR-0019](adr/0019-structlog-otel-prometheus.md).

## Logs

structlog, one JSON object per line on stdout (`SYNITREE_LOG_FORMAT=console` for humans). Context travels in `contextvars`, so every line written while handling a request carries its identifiers without passing them around.

| Field | Source | Since |
|---|---|---|
| `timestamp` | ISO 8601, UTC | M0 |
| `level`, `event` | structlog | M0 |
| `request_id` | `X-Request-ID` if safe (`[A-Za-z0-9._-]{1,128}`), otherwise a new UUID; echoed in the response header and in problem bodies | M0 |
| `tenant_id` | Bound after authentication | M1 |
| `connection_id`, `pair_id`, `outbox_id` | Bound by data-plane loops | M2 |
| `trace_id`, `span_id` | OpenTelemetry context | M5 |

The access log is Synitree's own (`synitree.http`), not uvicorn's, so it records the **route template** (`/v1/connections/{connection_id}`) as well as the path. Admin-listener requests are measured but not logged, so probes don't flood the output. Third-party stdlib loggers (uvicorn, alembic) are routed through the same formatter.

Never logged: credentials, API keys, record payloads. Payload fingerprints (hashes) are logged instead.

## Metrics

Prometheus text format on the admin listener at `/metrics`. Label values are bounded: routes are templates, methods are a fixed set, statuses are codes, and tenant ids never appear as labels (that would grow without bound).

| Metric | Type | Labels | Since |
|---|---|---|---|
| `synitree_http_requests_total` | counter | method, route, status | M0 |
| `synitree_http_request_duration_seconds` | histogram | method, route | M0 |
| `synitree_ingest_changes_total` | counter | connector, outcome | M2 |
| `synitree_outbox_pending` | gauge | state | M2 |
| `synitree_outbox_oldest_pending_age_seconds` | gauge | — | M2 |
| `synitree_delivery_attempts_total` | counter | connector, outcome (`ok`, `retryable`, `permanent`, `fenced`) | M3 |
| `synitree_delivery_duration_seconds` | histogram | connector | M3 |
| `synitree_breaker_open` | gauge | connector | M3 |
| `synitree_dlq_size` | gauge | — | M3 |
| `synitree_conflicts_open` | gauge | — | M4 |
| `synitree_reconcile_drift_total` | counter | kind (`missing`, `extra`, `diverged`) | M5 |

## Traces (M5)

OpenTelemetry SDK with OTLP export, configured through the standard `OTEL_*` environment variables. One change produces one trace even when it spans processes and hours:

```mermaid
flowchart LR
    ingest[ingest span] --> plan[plan span]
    plan -->|W3C traceparent stored on outbox row| deliver1[delivery attempt 1]
    plan --> deliver2[delivery attempt 2 after retry]
```

The planner writes the W3C `traceparent` onto each outbox row; delivery workers start their span with that parent, so retries hours later still join the original trace.

## Probes

| Endpoint | Meaning | Touches dependencies |
|---|---|---|
| `GET /livez` | The process is running | No, so a database outage doesn't trigger restarts |
| `GET /readyz` | Dependencies answer within 2 s | Yes (`SELECT 1` on the app pool) |

Both are on the admin listener. `synitree healthcheck` wraps `/readyz` for container health checks.

## SLOs (M5)

| SLO | Target | Measured from |
|---|---|---|
| API availability | 99.9% of requests not 5xx, 30-day window | `synitree_http_requests_total` |
| Sync freshness | 99% of changes delivered within 60 s of capture | capture and delivery timestamps on outbox rows |
| Queue health | Oldest pending outbox entry younger than 5 minutes | `synitree_outbox_oldest_pending_age_seconds` |

Alerts fire on multi-window burn rates, not on single bad minutes. Grafana dashboards ship in `deploy/grafana/` in M5.

## Profiling

M6 adds on-demand profiling with py-spy against running workers; findings and flame graphs go in [benchmarks.md](benchmarks.md).
