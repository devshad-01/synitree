# 0020 — Environment-only configuration with pydantic-settings

- Status: Accepted
- Date: 2026-12-04

## Context

Synitree runs in containers and on laptops. Configuration includes secrets (database URLs with
passwords, encryption keys). Different roles need different settings: `version` needs none, `serve`
needs the app database, `worker` also needs the system database, `migrate` needs the owner URL.
Misconfiguration should stop the process at start-up with a clear message, not fail an hour later
inside a request.

## Decision

- All process configuration comes from **environment variables prefixed `SYNITREE_`**, loaded once
  into a frozen `pydantic-settings` model (`synitree.platform.config.Settings`).
- **Typed and validated** at start-up:
  - database URLs are `SecretStr` and checked as Postgres DSNs;
  - listen addresses parse into a `ListenAddress(host, port)` value object (IPv6 brackets supported);
  - log level is a `Literal`, log format a `StrEnum`, timeouts are bounded floats;
  - `SYNITREE_ENCRYPTION_KEYS` is an ordered, comma-separated list of `id:base64key`, checked for
    32-byte length, valid base64 and unique ids (ADR-0018).
- Fields parsed by custom validators are annotated **`NoDecode`**, so pydantic-settings doesn't try to
  JSON-decode them first.
- **Role-specific requirements** use `Settings.require(*names)`, which raises `ConfigError` naming the
  missing environment variables. The CLI maps invalid or missing configuration to exit code 2.
- Secrets never print: `SecretStr` and a redacting `EncryptionKey.__repr__`; a test asserts no secret
  appears in `repr(Settings())`.
- Per-tenant and per-pair behaviour is data in the database, not process configuration.

## Consequences

Positive:
- Identical behaviour in Docker, Kubernetes, CI and a shell; works with any secret manager that injects
  environment variables.
- Fail-fast with actionable messages ("missing required configuration: SYNITREE_DATABASE_URL").
- One typed object passed explicitly, with no global config lookups scattered through the code.

Negative:
- No hierarchical configuration. Fine, since complex settings belong in the database.
- Environment variables can be visible to other processes on the host. Acceptable in container
  deployments; file-based secrets can be added through pydantic-settings' secrets directory later.
- Developers must export several variables. The Makefile and compose file provide local defaults.

## Alternatives considered

| Alternative | Why not |
|---|---|
| YAML/TOML config files | Mounting and format handling for little benefit; secrets still need a separate path |
| dynaconf / hydra | Powerful layering we don't need |
| Plain `os.environ` reads | No validation, no types, failures surface late |
| CLI flags | Poor fit for secrets; visible in process listings |
