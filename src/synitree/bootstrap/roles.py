"""Role entry points: `serve`, `worker`, `migrate`. Each builds only what it needs."""

import asyncio
from typing import Any

from fastapi import FastAPI
from prometheus_client import CollectorRegistry

from synitree.bootstrap.build_info import build_info
from synitree.bootstrap.lifecycle import Service, install_signal_handlers, supervise
from synitree.bootstrap.services import HttpService, IdleWorker
from synitree.controlplane.api_keys import repository as api_keys_db
from synitree.controlplane.api_keys.api import api_keys_router
from synitree.controlplane.api_keys.service import ApiKeyService, Authenticator
from synitree.controlplane.connections import repository as connections_db
from synitree.controlplane.connections.api import connections_router
from synitree.controlplane.connections.service import ConnectionService
from synitree.controlplane.sync_pairs import repository as sync_pairs_db
from synitree.controlplane.sync_pairs.api import sync_pairs_router
from synitree.controlplane.sync_pairs.service import SyncPairService
from synitree.controlplane.tenants import repository as tenants_db
from synitree.controlplane.tenants.api import tenants_router
from synitree.controlplane.tenants.service import TenantService
from synitree.platform.config import ConfigError, EncryptionKey, Settings, secret
from synitree.platform.crypto.envelope import Keyring
from synitree.platform.db import migrator
from synitree.platform.db.pools import Database, lifespan
from synitree.platform.egress.policy import EgressPolicy
from synitree.platform.http.app_factory import create_admin_app, create_api_app
from synitree.platform.http.auth import operator_dependency, principal_dependency
from synitree.platform.http.ratelimit import RateLimiter, TokenBuckets
from synitree.platform.telemetry.metrics import HttpMetrics
from synitree.shared.clock import SystemClock

_UNUSED_DSN = "postgresql://unused@localhost/unused"


def build_api_app(settings: Settings, metrics: HttpMetrics, db: Database) -> FastAPI:
    """The public API: every context's service wired to its adapters, behind one auth edge."""
    if db.system is None:
        raise ConfigError("the API needs SYNITREE_SYSTEM_DATABASE_URL for key lookup")
    if not settings.encryption_keys:
        raise ConfigError("the API needs SYNITREE_ENCRYPTION_KEYS to protect credentials")
    clock = SystemClock()
    keyring = Keyring(settings.encryption_keys)
    egress = EgressPolicy(settings.egress_allowed_networks)
    authenticator = Authenticator(api_keys_db.system_scope(db.system), clock)
    per_key, per_tenant = settings.rate_limit_per_key, settings.rate_limit_per_tenant
    limiter = RateLimiter(
        TokenBuckets("key", per_key, clock) if per_key else None,
        TokenBuckets("tenant", per_tenant, clock) if per_tenant else None,
    )
    principal = principal_dependency(authenticator.authenticate, limiter)
    operator_token = settings.operator_token
    operator = operator_dependency(operator_token.get_secret_value() if operator_token else None)

    tenants = TenantService(tenants_db.tenant_scope(db.app), clock)
    api_keys = ApiKeyService(api_keys_db.tenant_scope(db.app), clock)
    connections = ConnectionService(connections_db.tenant_scope(db.app), keyring, egress, clock)
    sync_pairs = SyncPairService(sync_pairs_db.tenant_scope(db.app), clock)

    return create_api_app(
        version=build_info().version,
        metrics=metrics,
        max_body_bytes=settings.max_body_bytes,
        routers=[
            tenants_router(tenants, principal, operator),
            api_keys_router(api_keys, principal),
            connections_router(connections, principal),
            sync_pairs_router(sync_pairs, principal),
        ],
    )


def openapi_document() -> dict[str, Any]:
    """The contract as the code defines it. Pools are built but never opened."""
    db = Database(_UNUSED_DSN, _UNUSED_DSN, max_size=1)
    settings = Settings(encryption_keys=(EncryptionKey("unused", bytes(32)),))
    app = build_api_app(settings, HttpMetrics(CollectorRegistry()), db)
    app.version = "0"
    return app.openapi()


def _database(settings: Settings) -> Database:
    system = settings.system_database_url
    return Database(
        secret(settings.database_url),
        secret(system) if system else None,
        settings.db_pool_max_size,
    )


def _admin(
    settings: Settings, db: Database, registry: CollectorRegistry, metrics: HttpMetrics
) -> HttpService:
    app = create_admin_app(
        version=build_info().version,
        metrics=metrics,
        registry=registry,
        checks={"database": db.ping},
    )
    return HttpService("admin", app, settings.admin_addr)


async def _run(settings: Settings, db: Database, services: list[Service]) -> None:
    stop = asyncio.Event()
    install_signal_handlers(stop)
    async with lifespan(db):
        await supervise(services, stop, settings.shutdown_timeout)


async def serve(settings: Settings) -> None:
    settings.require("database_url", "system_database_url", "encryption_keys")
    registry = CollectorRegistry()
    metrics = HttpMetrics(registry)
    db = _database(settings)
    api = HttpService("api", build_api_app(settings, metrics, db), settings.http_addr)
    await _run(settings, db, [api, _admin(settings, db, registry, metrics)])


async def worker(settings: Settings) -> None:
    settings.require("database_url", "system_database_url")
    registry = CollectorRegistry()
    metrics = HttpMetrics(registry)
    db = _database(settings)
    await _run(settings, db, [IdleWorker(), _admin(settings, db, registry, metrics)])


def migrate_up(settings: Settings, revision: str) -> None:
    settings.require("migrate_database_url")
    migrator.upgrade(secret(settings.migrate_database_url), revision)


def migrate_down(settings: Settings, revision: str) -> None:
    settings.require("migrate_database_url")
    migrator.downgrade(secret(settings.migrate_database_url), revision)


def migrate_status(settings: Settings) -> tuple[str | None, str | None]:
    settings.require("migrate_database_url")
    return migrator.current(secret(settings.migrate_database_url)), migrator.head()
