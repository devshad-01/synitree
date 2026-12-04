# Security

## Reporting

Report vulnerabilities privately through GitHub's "Report a vulnerability" on this repository. Please don't open a public issue. Expect an acknowledgement within 72 hours.

## Scope

Synitree stores credentials for external systems and makes outbound requests on tenants' behalf. Areas of most interest:

- Cross-tenant data access (row-level security, API-key scoping)
- Server-side request forgery through connection URLs or webhooks
- Credential exposure (logs, errors, storage)
- Webhook signature bypass or replay

The design and mitigations are in [10 — Threat model](docs/10-threat-model.md).

## Supported versions

Only the latest commit on `main` is supported until `v0.1.0`.
