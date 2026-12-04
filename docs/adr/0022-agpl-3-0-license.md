# 0022 — AGPL-3.0 licence

- Status: Accepted
- Date: 2026-12-04

## Context

Synitree is published openly as a portfolio project and may later become a product. The licence must
allow anyone to read, run and learn from it, and must not let a third party take it, offer it as a
hosted service and keep its improvements closed. It should also leave room for commercial licensing
later.

## Decision

- License the project under **AGPL-3.0-only** (`LICENSE`, and `license = "AGPL-3.0-only"` in both
  packages' metadata).
- AGPL's network clause means anyone who offers a modified Synitree as a network service must offer
  their modified source to its users.
- While the author is the **sole copyright holder**, they can also offer the code under other terms
  (dual licensing), for example to a customer who can't accept AGPL.
- External contributions will require a contributor licence agreement or a DCO plus licence grant
  (decided before the first external contribution, recorded in `CONTRIBUTING.md`), so dual licensing
  stays possible.
- Third-party dependencies must have AGPL-compatible licences. A licence check joins CI before the first
  release.

## Consequences

Positive:
- The code is open to read and run; hosted forks must share their changes.
- Commercial licensing remains an option.
- Signals seriousness about open source in a portfolio context.

Negative:
- Some companies forbid AGPL software internally, which limits adoption and contributors.
- Dual licensing needs contributor agreements, which add friction for contributors.
- The `synitree-sdk` under AGPL may deter proprietary connector authors. Revisit: relicensing the SDK
  alone under a permissive licence (Apache-2.0) is possible later while the author holds copyright.

## Alternatives considered

| Alternative | Why not |
|---|---|
| MIT / Apache-2.0 | Allows closed hosted forks with no obligation to share improvements |
| GPL-3.0 | No network clause; SaaS use doesn't trigger source sharing |
| Business Source Licence | Not open source; deters contributors and reviewers |
| No licence | All rights reserved by default; nobody may legally use it |
