# 0003 — Python 3.14 with asyncio structured concurrency

- Status: Accepted
- Date: 2026-12-04

## Context

Almost all of Synitree's work is waiting: on Postgres, on external APIs, on timers for retries and
leases. A process has to run many independent loops at once (an HTTP server, an admin server, pollers,
delivery workers) and shut them all down cleanly on SIGTERM without losing or duplicating work.

Python offers threads, processes and asyncio. The free-threaded build of CPython exists but isn't the
default, and not every C extension supports it.

## Decision

- Target **Python 3.14** (`requires-python = ">=3.14"`): deferred annotation evaluation, `TaskGroup`,
  `asyncio.timeout`, `typing.override` and current typing features without back-compat shims.
- Use **asyncio** for all I/O. Every long-running component is a `Service` with
  `async def run(self, stop: asyncio.Event)`.
- `synitree.bootstrap.lifecycle.supervise()` runs services inside one `asyncio.TaskGroup`:
  - all services share one `stop` event, set by SIGINT/SIGTERM handlers installed on the loop;
  - when any service returns or raises, `stop` is set so the others drain;
  - a deadline task cancels anything still running `shutdown_timeout` seconds after `stop` and
    raises `ShutdownTimeoutError`;
  - an exception in one service cancels the rest and surfaces as an `ExceptionGroup`.
- uvicorn runs embedded (`uvicorn.Server.serve()`), with its own signal capture disabled so the
  supervisor alone owns signals. This is what lets one process run the API and admin servers together.
- Every await on an external system has a timeout. Blocking calls never run on the event loop; if one
  is unavoidable it goes through `asyncio.to_thread`.
- Workers scale out by **processes** (more replicas), not threads. We don't depend on the free-threaded
  build.

## Consequences

Positive:
- Thousands of concurrent waits per process at little memory cost.
- Structured concurrency means no orphaned tasks: a crash or a signal winds everything down
  deterministically, which the tests prove.
- Cancellation is explicit and testable.

Negative:
- One blocking call stalls the whole process. Mitigated by ruff's `ASYNC` rules, async drivers only,
  and review.
- CPU-heavy work (large merges, big payload transforms) competes with I/O on one core. Measured in M6;
  if needed it moves to a process pool.
- Async code is harder for newcomers. Kept readable by the single `Service` shape.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Threads (sync stack) | Higher memory per concurrent wait, harder cancellation, GIL contention on CPython builds with a GIL |
| Free-threaded CPython | Not yet the default; extension support is uneven; asyncio already covers an I/O-bound workload |
| trio / anyio | Excellent structured concurrency, but the stack (psycopg, uvicorn, FastAPI) is asyncio-first; 3.11+ TaskGroup closes most of the gap |
| gevent | Monkey-patching hides control flow and confuses tracing and debugging |
| Python 3.12/3.13 | Fine, but 3.14 is installed and current; no compatibility constraint argues for older |
