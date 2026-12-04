# Benchmarks

Status: Design — numbers land in M6

This page will publish Synitree's measured performance, with enough method that anyone can reproduce it. No numbers are claimed before M6.

## What will be measured

| Question | Metric |
|---|---|
| Throughput | Changes delivered per second at steady state, by worker count (1, 2, 4, 8) |
| Latency | Capture-to-delivery p50, p95 and p99 |
| Claim efficiency | Outbox claim query time and lock contention as the backlog grows (10³ to 10⁶ rows) |
| Fairness | Delivery latency of a small tenant while a large tenant has a 10⁶-row backlog |
| Recovery | Time to drain a backlog after a destination recovers from an outage |
| API | Control-plane requests per second and p99 latency per `serve` process |
| Cost of correctness | Throughput with fencing and head-of-line ordering on vs a naive claim (for explanation only) |

## Method

- Workload generated against the `fake` connector with configurable latency, so the measurement is of Synitree, not of a third-party API.
- Warm-up period discarded; each configuration run at least 3 times; medians reported with spread.
- PostgreSQL and workers on separate hosts or containers with pinned CPU limits.
- Profiles (py-spy flame graphs) captured for the slowest configuration and linked from this page.

## Environment

To be recorded for every published run: CPU model and core count, memory, disk type, PostgreSQL version and non-default settings, Python version, Synitree commit, worker and pool settings.

## Reproducing

M6 adds a `make bench` target and a load-generation script under `tests/bench/`. The exact commands for each published table will be listed beside it.

## Results

None yet.
