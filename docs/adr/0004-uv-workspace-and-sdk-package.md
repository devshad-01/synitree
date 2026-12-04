# 0004 — uv workspace, src layout and a separate SDK package

- Status: Accepted
- Date: 2026-12-04

## Context

Synitree has two audiences. Operators run the engine. Connector authors implement the contract for a
new external system. The connector contract has to be stable, small and installable without pulling in
FastAPI, psycopg and the rest of the engine.

Python packaging has converged on `pyproject.toml`, lock files and fast resolvers. Builds must be
reproducible on a laptop, in CI and in the container image.

## Decision

- Use a **uv workspace** with two members:
  - `synitree` (root): the engine, `src/synitree/`;
  - `synitree-sdk` (`packages/synitree-sdk/`): the connector contract, `src/synitree_sdk/`, with
    **zero runtime dependencies**.
- **src layout** for both, so tests import the installed package rather than the working directory.
- Build backend **`uv_build`**. Both packages ship `py.typed`.
- **`uv.lock` is committed**; CI and the Dockerfile use `uv sync --locked`, so an out-of-date lock fails
  the build instead of silently resolving something new.
- Development tools (ruff, mypy, import-linter, deptry, pytest and plugins, pre-commit) live in the
  `dev` dependency group and run through `uv run`, pinned by the same lock.
- **deptry** checks for missing, unused and transitive-only imports. **pip-audit** checks locked
  runtime dependencies against known vulnerabilities in CI.
- The SDK must never import `synitree`. import-linter enforces it (ADR-0005).

## Consequences

Positive:
- Connector authors depend on a tiny package with a clear surface; the engine can change freely behind
  it.
- One lock covers both packages and all tools: same versions everywhere.
- uv is fast enough that CI and Docker layers stay quick.
- deptry keeps declared dependencies honest. It already caught `starlette` and `psycopg_pool` being
  imported while only declared transitively.

Negative:
- Two `pyproject.toml` files to keep consistent. Small cost.
- uv is younger than pip and Poetry. Mitigated by the lock being standard enough to export to
  `requirements.txt` (the audit does exactly that).
- The SDK's stability promise constrains changes to it. That's the point, but it slows them down.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Poetry | Slower; its own lock and plugin model; uv covers workspaces natively |
| pip + pip-tools | Workable, but no workspace support and more glue scripts |
| Hatch / PDM | Viable; uv's speed and single tool for Python, venv, lock and run won |
| SDK inside the engine package | Connector authors would install the whole engine; the contract would blur into internals |
| Flat layout | Tests can pass against the working tree while the installed package is broken |
