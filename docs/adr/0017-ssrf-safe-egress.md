# 0017 — SSRF-safe egress

- Status: Accepted
- Date: 2026-12-04

## Context

Tenants configure the base URLs Synitree calls (self-hosted instances, webhook targets). A malicious
or careless tenant could point a connection at `http://169.254.169.254/` (cloud metadata),
`http://localhost:9090/` (our admin listener), the database host, or anything on the internal network.
Validating the URL string once isn't enough: DNS can resolve to an internal address, DNS can change
between check and connect (rebinding), and redirects can bounce to internal hosts.

## Decision

All outbound HTTP from connectors goes through one **egress client**, an `httpx.AsyncClient` with a
custom transport:

1. **Resolve** the hostname ourselves (async resolver) to all candidate addresses.
2. **Validate every address** against a deny list: loopback, RFC 1918 private ranges, link-local
   (including `169.254.169.254` and `fd00:ec2::254`), CGNAT `100.64.0.0/10`, unique-local IPv6,
   multicast, unspecified and reserved ranges, and IPv4-mapped IPv6 forms of all of these. Reject if
   any address is denied.
3. **Connect to the validated IP**, pinning it for this request, while sending the original hostname as
   the TLS SNI and `Host` header. The address checked is the address used, which defeats rebinding.
4. **Redirects** are followed manually, up to a small limit, with every hop going back through steps
   1–3. Scheme changes to anything but `https` (or `http` where the connection explicitly allows it)
   are refused.
5. Timeouts on connect, read and total; a response size cap; no proxy from the environment.

- An explicit, operator-configured allow list can permit private ranges for self-hosted deployments.
  Tenants can't configure it.
- Every block is logged and counted (`synitree_egress_blocked_total{reason}`).
- Unit tests cover each range and encoding trick (decimal IPs, IPv6 brackets, mapped addresses), plus
  rebinding and redirect-to-internal cases with respx.

## Consequences

Positive:
- Tenants can't use Synitree to reach internal infrastructure.
- One choke point for egress policy, timeouts and observability.

Negative:
- Custom transport code to maintain, where TLS and SNI details are easy to get wrong. Covered by
  integration tests against a local TLS server.
- Self-hosted deployments with private targets need operator configuration.
- Our own DNS resolution takes over some of httpx's defaults (happy eyeballs).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Validate URL string only | Defeated by DNS names pointing inward |
| Resolve-then-validate, but let httpx re-resolve | Time-of-check/time-of-use gap: DNS rebinding |
| Egress proxy (Smokescreen-style) | Good in larger deployments; another service to run. Compatible as an optional layer later |
| Network policy only | Necessary in production, but not sufficient on a laptop or a flat network |
