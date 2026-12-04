# 10 — Threat model

Status: Design — controls land across M1 (auth, credential encryption), M3 (SSRF egress) and M4 (webhook signing); M0 provides tenant isolation and safe error handling

## Assets

| Asset | Why it matters |
|---|---|
| External-system credentials | Synitree holds tokens that can read and write customers' systems |
| Tenant data in transit | Records pass through the change log, outbox and base snapshots |
| API keys | Grant full control of a tenant's sync configuration |
| Encryption keys | Decrypt every stored credential |
| Worker network position | Workers make outbound HTTP calls to URLs that customers supply |

## Trust boundaries

```mermaid
flowchart LR
    client([API client]) -- "TB1: API key over HTTPS" --> serve
    ext([External system]) -- "TB2: signed webhook" --> serve
    serve --> db[(PostgreSQL)]
    worker --> db
    worker -- "TB3: egress to customer URLs" --> sys([External systems])
    op([Operator]) -- "TB4: env vars, admin port" --> serve
```

## STRIDE

| Threat | Example | Control | Milestone |
|---|---|---|---|
| **Spoofing** | Stolen or guessed API key | 256-bit random keys, stored as SHA-256 hashes, shown once, prefix for identification, revocable | M1 |
| | Forged webhook | Standard Webhooks HMAC-SHA256 signature, timestamp tolerance of 5 minutes, replay cache of message ids | M4 |
| **Tampering** | Tenant A edits tenant B's rows | FORCE RLS, `WITH CHECK`, tenant only from the credential ([09](09-multitenancy.md)) | M0 |
| | Stale worker overwrites newer state after losing its lease | Fencing tokens checked in every commit ([ADR-0012](adr/0012-lease-fencing-tokens.md)) | M3 |
| **Repudiation** | "We never changed that mapping" | Audit columns (`created_by`, `updated_by`, key id) on control-plane writes; structured logs with request id | M1 |
| **Information disclosure** | Credentials in logs or errors | `SecretStr` config, redacted reprs, envelope encryption at rest, problem bodies never include exception text | M0/M1 |
| | Error messages confirm another tenant's resource exists | Cross-tenant lookups return the same 404 as missing ones | M1 |
| | SSRF: connection URL points at `169.254.169.254` or `10.0.0.5` | SSRF-safe egress: resolve, reject private/link-local/loopback/metadata ranges, connect to the pinned IP, re-check on redirects ([ADR-0017](adr/0017-ssrf-safe-egress.md)) | M3 |
| **Denial of service** | Huge request bodies | Body limit enforced on declared and streamed bodies (413) | M0 |
| | One tenant floods the queue | Per-tenant rate limits and fair claiming ([09](09-multitenancy.md)) | M1/M6 |
| | Slow external system ties up workers | Per-request timeouts, circuit breaker with `paused_until`, bounded concurrency per destination | M3 |
| **Elevation of privilege** | SQL injection | Parameterised queries only; no string-built SQL ([ADR-0007](adr/0007-psycopg-raw-sql-unit-of-work-alembic.md)) | M0 |
| | Application role gains DDL | Runtime roles own nothing; only `synitree_owner` runs migrations | M0 |
| | Admin endpoints exposed publicly | Admin listener separate from the API, bound to 127.0.0.1 by default | M0 |

## Credential encryption

Credentials are envelope-encrypted ([ADR-0018](adr/0018-envelope-encryption-credentials.md)):

1. A random 256-bit data key encrypts the credential with AES-256-GCM. The tenant id and connection id are bound as associated data, so a ciphertext copied to another row fails to decrypt.
2. The data key is encrypted by the active key-encryption key from `SYNITREE_ENCRYPTION_KEYS` and stored next to the ciphertext with its key id.
3. **Rotation:** prepend a new key to `SYNITREE_ENCRYPTION_KEYS`. New writes use it; old rows still decrypt with older keys. A background job re-wraps data keys, after which the old key can be removed. See [13-operations.md](13-operations.md#rotate-encryption-keys).

A KMS-backed key provider is on the "Later" list in [14-roadmap.md](14-roadmap.md).

## Supply chain

- `uv.lock` pins every dependency; CI installs with `--locked`.
- `pip-audit` runs in CI against the exported runtime lock; any known vulnerability fails the build.
- The container runs as a non-root user and contains only the runtime virtualenv.

## Residual risks

- Environment variables are readable by other processes in the same container; accepted for container deployments.
- A compromised `synitree_system` credential exposes the tables granted to it across tenants; mitigated by keeping those grants minimal.
- Connectors run in-process ([ADR-0013](adr/0013-in-process-sdk-entry-points.md)); a malicious connector package would have full process access. Only reviewed, built-in connectors ship. Out-of-process plugins are on the "Later" list.
