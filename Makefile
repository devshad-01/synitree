.DEFAULT_GOAL := help
COMPOSE := docker compose -f deploy/compose.yaml
export SYNITREE_DATABASE_URL ?= postgresql://synitree_app:app_dev_password@127.0.0.1:5432/synitree
export SYNITREE_SYSTEM_DATABASE_URL ?= postgresql://synitree_system:system_dev_password@127.0.0.1:5432/synitree
export SYNITREE_MIGRATE_DATABASE_URL ?= postgresql://synitree_owner:owner_dev_password@127.0.0.1:5432/synitree
export SYNITREE_LOG_FORMAT ?= console
export SYNITREE_OPERATOR_TOKEN ?= dev-operator-token-not-for-production
export SYNITREE_ENCRYPTION_KEYS ?= dev:r2pEEt15gi8j7xDJBlvkFGBFAyJWzAz0EUJHTNioSbQ=

.PHONY: help setup up down reset migrate serve worker test test-unit test-integration test-e2e \
        lint fmt typecheck arch deps openapi audit image ci

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

setup: ## Install dependencies and git hooks
	uv sync --locked
	uv run pre-commit install

up: ## Start PostgreSQL
	$(COMPOSE) up -d --wait postgres

down: ## Stop the stack
	$(COMPOSE) --profile app down

reset: ## Stop the stack and delete its data
	$(COMPOSE) --profile app down --volumes

migrate: ## Apply migrations to the local database
	uv run synitree migrate up

serve: ## Run the API locally
	uv run synitree serve

worker: ## Run the worker locally
	uv run synitree worker

test: ## All tests with coverage
	uv run pytest --cov --cov-report=term

test-unit: ## Fast tests, no Docker
	uv run pytest -m "not integration and not e2e and not chaos"

test-integration: ## Tests against a throwaway PostgreSQL container
	uv run pytest -m integration

test-e2e: ## Run the real process against PostgreSQL
	uv run pytest -m e2e

lint: ## Lint and format check
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Format and autofix
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## mypy --strict
	uv run mypy

arch: ## Architecture contracts
	uv run lint-imports

deps: ## Unused, missing or misplaced dependencies
	uv run deptry src packages/synitree-sdk/src

openapi: ## Regenerate api/openapi.json
	uv run synitree openapi > api/openapi.json

audit: ## Known vulnerabilities in locked runtime dependencies
	uv export --locked --no-dev --no-emit-workspace --format requirements-txt \
		| uvx pip-audit --strict --disable-pip -r /dev/stdin

image: ## Build the container image
	docker build --build-arg SYNITREE_BUILD_COMMIT=$$(git rev-parse --short HEAD 2>/dev/null || echo dev) -t synitree:dev .

ci: lint typecheck arch deps test ## Everything CI runs, locally
