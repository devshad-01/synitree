# Provenance

Status: Maintained with every milestone

Synitree is a clean-room project. Its design and code come from public sources and the author's own work. No proprietary code, documentation, schemas, data or internal knowledge from any employer or client informs this project, and none will be added.

## Sources

| Topic | Public sources |
|---|---|
| Row-level security, roles, `SKIP LOCKED`, transaction-local settings | PostgreSQL documentation |
| Error responses | RFC 9457, *Problem Details for HTTP APIs* |
| Webhook signing | The Standard Webhooks specification |
| Transactional outbox, idempotent consumers | Published articles and books on microservice and integration patterns |
| Lease fencing tokens | Published writing on distributed locking and fencing |
| Three-way merge | Published material on version control and data-synchronisation merge algorithms |
| SSRF prevention | OWASP SSRF Prevention Cheat Sheet |
| Envelope encryption | Public cloud KMS documentation and NIST guidance on AES-GCM |
| Python tooling and frameworks | Official documentation of Python, asyncio, FastAPI, Starlette, Pydantic, psycopg, Alembic, uv, ruff, mypy, import-linter, pytest, hypothesis and testcontainers |

## Log

| Date | Entry |
|---|---|
| 2026-12-04 | Project rebuilt from scratch in Python 3.14. Earlier prototype code, documents and history were discarded rather than carried over. All docs and ADRs written fresh from the sources above. |
