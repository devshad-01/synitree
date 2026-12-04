# Contributing

## Setup

```sh
make setup   # uv sync --locked, pre-commit hooks
make up      # PostgreSQL for local runs (tests start their own container)
```

## Before you push

```sh
make ci      # lint, typecheck, arch, deps, test
```

CI runs the same steps plus a dependency audit and an image build.

## Rules

- **Read [15 — Code architecture](docs/15-code-architecture.md) and [16 — Engineering standards](docs/16-engineering-standards.md) first.** Layering is enforced by import-linter; a broken contract fails CI.
- **One milestone at a time.** Each milestone updates the affected docs and `CHANGELOG.md` in the same change.
- **Decisions get an ADR.** Copy [the template](docs/adr/0000-template.md). Accepted ADRs are not edited; a new ADR supersedes an old one.
- **API changes update the snapshot:** `make openapi`, then commit `api/openapi.json`.
- **Schema changes are Alembic revisions** in `src/synitree/platform/db/migrations/versions/`, written as raw SQL with a working `downgrade()`.
- **Clean room.** Only public sources inform this project; record new ones in [provenance](docs/provenance.md).

## Commit messages

`type(scope): imperative summary`, with a body that explains why. Types: `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`.
