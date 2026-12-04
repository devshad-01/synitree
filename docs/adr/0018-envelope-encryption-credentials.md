# 0018 — Envelope encryption for connection credentials

- Status: Accepted
- Date: 2026-12-04

## Context

Connections store tenants' credentials for external systems: API tokens, OAuth refresh tokens,
passwords. A database dump, a misconfigured backup or a SQL injection must not reveal them. Keys must
be rotatable without downtime, and without re-encrypting every row in one risky migration.

## Decision

- **Envelope encryption** with AES-256-GCM (`cryptography`'s AEAD):
  - each credential blob is encrypted with a fresh random 256-bit **data encryption key (DEK)** and a
    random 96-bit nonce;
  - the DEK is encrypted ("wrapped") with a **key encryption key (KEK)** from the keyring;
  - the row stores `{kek_id, wrapped_dek, nonce, ciphertext}`.
- **Associated data** binds the ciphertext to its context:
  `tenant_id || connection_id || purpose`. A blob copied to another tenant's row fails to decrypt.
- The **keyring** comes from `SYNITREE_ENCRYPTION_KEYS` (ADR-0020): an ordered list of
  `id:base64(32 bytes)`. The **first** key wraps new DEKs; all keys can unwrap. Config validation
  enforces length, base64 and unique ids at start-up.
- **Rotation**: prepend a new key and deploy; new writes use it. A background re-wrap job rewraps DEKs
  (not data) under the new KEK; once no rows reference the old id, remove it.
- Plaintext credentials exist only in memory while calling a connector. They're never logged, never
  returned by the API (write-only fields) and redacted in `repr`.
- The key provider sits behind a port. A KMS-backed provider (AWS KMS, Vault Transit) can replace the
  env keyring without touching callers.

## Consequences

Positive:
- A database leak alone reveals nothing usable.
- Rotation is cheap (rewrap DEKs) and online.
- Associated data stops cut-and-paste attacks between tenants and rows.

Negative:
- Losing every KEK loses every credential. Operators must back up keys separately from the database;
  `docs/13-operations.md` says so prominently.
- Env-held KEKs are only as safe as the host. KMS is the upgrade path.
- Slight CPU cost per decrypt, negligible next to network calls.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Encrypt directly with one master key | Rotation means re-encrypting every row; no per-row key separation |
| pgcrypto in the database | Keys end up in SQL statements and logs; the DB sees plaintext |
| Fernet | Fine primitive, but no associated data and fixed AES-128-CBC+HMAC; AEAD with AAD fits better |
| External secret store per credential | Operationally heavy; one network call per credential read |
