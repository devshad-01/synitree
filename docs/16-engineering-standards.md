# 16 — Engineering standards

Status: Implemented (M0); enforced by CI and pre-commit

The rules every change follows. Where a tool can enforce a rule, it does; the rest is review.

## Types

- `mypy --strict` over `src/`, `packages/` **and** `tests/`, with `warn_unreachable` and the `ignore-without-code`, `redundant-expr`, `truthy-bool` and `explicit-override` error codes.
- No `Any` in `domain.py`, `ports.py` or `service.py`. At the edges, `Any` is acceptable only where a library forces it (ASGI scopes, JSON bodies), and is narrowed immediately.
- Overriding methods carry `@override` (`typing.override`).
- Identifiers that must not be mixed up get a `NewType` (`TenantId`, `ConnectionId`).
- `# type: ignore` always names its error code and is rare enough to review individually.

## Lint and format

ruff for both, line length 100, target `py314`. Enabled rule families include pycodestyle, pyflakes, isort, pep8-naming, pyupgrade, bugbear, builtins, comprehensions, simplify, return, pie, pytest-style, **async** (`ASYNC`), **bandit** (`S`), blind-except, boolean-trap, datetime-tz, print, eradicate, pylint, tryceratops, perflint and ruff's own rules. Exceptions are per-file and justified in `pyproject.toml`.

## Errors

- Business failures raise subclasses of `SynitreeError` (`ValidationFailedError`, `NotFoundError`, `ConflictError`, `UnauthenticatedError`, `ForbiddenError`, `RateLimitedError`, `UnavailableError`). Each has a stable `code` that clients can switch on.
- Domain and service code never knows about HTTP. `platform/http/problems.py` maps errors to RFC 9457 bodies in one place.
- Problem bodies never contain exception text, stack traces, SQL or secrets. Unexpected exceptions become `500` with `code: internal` and the request id, and the traceback goes to the log.
- Catch specific exceptions. A broad `except Exception` is allowed only at process boundaries (readiness checks, the outermost middleware, worker loops) and must log.

## Logging

- structlog, keyword arguments, an event name that is a short lowercase phrase: `log.info("delivery committed", outbox_id=…)`.
- Context fields come from contextvars: `request_id` (M0), `tenant_id` (M1), `trace_id` and `span_id` (M5). Don't pass them by hand.
- Never log credentials, API keys, encryption keys or record payloads. Log ids and hashes.
- Levels: `debug` for diagnostics, `info` for lifecycle and state changes, `warning` for recovered problems, `error` for failures needing attention.

## Async

- **Structured concurrency only.** Tasks are created inside an `asyncio.TaskGroup` (or the supervisor). No fire-and-forget `create_task` whose result nobody awaits.
- **No blocking calls on the event loop.** No `time.sleep`, synchronous HTTP, synchronous database drivers or CPU-heavy work in coroutines. Use the async driver or `asyncio.to_thread` deliberately. ruff's `ASYNC` rules catch the common cases.
- **Timeouts everywhere** that touch the network: `asyncio.timeout(...)` or client-level timeouts. No call may wait forever.
- **Cancellation safety.** Never swallow `CancelledError`. Code holding a lease, lock or transaction must release it in `finally` or an `async with`. Assume any `await` can be cancelled.
- Time comes from an injected `Clock`, never from `datetime.now()` in business logic, so tests control it.

## Naming and structure

- Modules and functions `snake_case`, classes `PascalCase`, constants `UPPER_SNAKE`. Exceptions end in `Error`.
- Context modules use the fixed names in [15-code-architecture.md](15-code-architecture.md#anatomy-of-a-context).
- Private helpers start with `_`. A module's public surface is what other packages are allowed to import.
- Comments explain *why* something non-obvious is the way it is. They don't narrate the code or its history.

## Database

- Raw, parameterised SQL in repositories ([ADR-0007](adr/0007-psycopg-raw-sql-unit-of-work-alembic.md)). Never build SQL with f-strings from input.
- Services get connections only from a unit of work.
- Every migration is raw SQL, reversible, and reviewed against the tenant-table checklist in [09-multitenancy.md](09-multitenancy.md#writing-a-tenant-table).
- Schema changes are expand-then-contract; see [13-operations.md](13-operations.md#migrations).

## Tests

- Markers follow directories: `tests/unit`, `tests/integration`, `tests/e2e`, `tests/chaos`, `tests/contract`. Put a test in the right directory and its marker follows.
- Integration tests use `testcontainers.community.postgres` with the production role script. No mocking of the database for SQL behaviour.
- Time-dependent logic is tested with `FakeClock`, never with `sleep`.
- Test names state the behaviour: `test_tenant_cannot_write_another_tenants_row`.
- One behaviour per test; parametrise variations.
- Warnings are errors (`filterwarnings = ["error"]`).
- Branch coverage gate: **85%**, measured across subprocesses so the e2e test of the real CLI counts. Coverage is a floor, not a goal; the invariants in [12-testing-strategy.md](12-testing-strategy.md) are the goal.

## API

- Code-first FastAPI; the generated OpenAPI document is committed to `api/openapi.json` and checked by a contract test ([ADR-0006](adr/0006-fastapi-code-first-openapi-snapshot.md)). Changing the API means running `make openapi` and committing the diff, which makes contract changes visible in review.
- Routers declare their full `/v1/...` prefix.
- Breaking changes require a new version prefix.

## Commits and pull requests

Commit messages:

```
type(scope): imperative summary of what and why

Optional body explaining the reason and any trade-off.
```

Types: `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`. Scope is the context or area (`delivery`, `http`, `db`). The body explains why; the diff already shows what.

Pull request checklist:

- [ ] `make ci` passes locally.
- [ ] Tests cover the behaviour, including failure paths.
- [ ] Docs updated where behaviour or design changed; ADR added for a new architectural decision.
- [ ] `CHANGELOG.md` updated (every milestone, and any user-visible change).
- [ ] `api/openapi.json` regenerated if the API changed.
- [ ] New grants to `synitree_system` justified in the migration.
