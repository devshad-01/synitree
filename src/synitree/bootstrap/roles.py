"""Role entry points: `serve`, `worker`, `migrate`. Each builds only what it needs."""

import asyncio
from typing import Any

from fastapi import FastAPI
from prometheus_client import CollectorRegistry

from synitree.bootstrap.build_info import build_info
from synitree.bootstrap.lifecycle import Service, install_signal_handlers, supervise
from synitree.bootstrap.services import HttpService, IdleWorker
from synitree.platform.config import Settings, secret
from synitree.platform.db import migrator
from synitree.platform.db.pools import Database, lifespan
from synitree.platform.http.app_factory import create_admin_app, create_api_app
from synitree.platform.telemetry.metrics import HttpMetrics


def build_api_app(settings: Settings, metrics: HttpMetrics) -> FastAPI:
    """The public API. Context routers are registered here as each milestone adds them."""
    return create_api_app(
        version=build_info().version,
        metrics=metrics,
        max_body_bytes=settings.max_body_bytes,
    )


def openapi_document() -> dict[str, Any]:
    """The contract as the code defines it, independent of the running version."""
    app = build_api_app(Settings(), HttpMetrics(CollectorRegistry()))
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
    settings.require("database_url")
    registry = CollectorRegistry()
    metrics = HttpMetrics(registry)
    db = _database(settings)
    api = HttpService("api", build_api_app(settings, metrics), settings.http_addr)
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
