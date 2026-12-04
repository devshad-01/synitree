"""Shared fixtures. Integration tests get one PostgreSQL 17 container per session, set up with the
same roles script production uses, so RLS is tested against the real privilege model."""

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from synitree.platform.db import migrator
from synitree.platform.db.pools import Database

ROOT = Path(__file__).resolve().parent.parent
INIT_DIR = ROOT / "deploy" / "postgres" / "init"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Markers follow the directory, so `-m "not integration"` can't miss a misplaced test."""
    for item in items:
        for marker in ("integration", "e2e", "chaos"):
            if f"/tests/{marker}/" in str(item.path):
                item.add_marker(marker)


@dataclass(frozen=True, slots=True)
class Dsns:
    owner: str
    app: str
    system: str


@pytest.fixture(scope="session")
def dsns() -> Iterator[Dsns]:
    from testcontainers.community.postgres import PostgresContainer  # noqa: PLC0415 - integration only

    container = PostgresContainer(
        "postgres:17-alpine", username="postgres", password="postgres", dbname="synitree"
    )
    container.with_volume_mapping(str(INIT_DIR), "/docker-entrypoint-initdb.d", "ro")
    with container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(5432)

        def url(user: str, password: str) -> str:
            return f"postgresql://{user}:{password}@{host}:{port}/synitree"

        yield Dsns(
            owner=url("synitree_owner", "owner_dev_password"),
            app=url("synitree_app", "app_dev_password"),
            system=url("synitree_system", "system_dev_password"),
        )


@pytest.fixture(scope="session")
def migrated(dsns: Dsns) -> Dsns:
    migrator.upgrade(dsns.owner)
    return dsns


@pytest.fixture(scope="session")
async def database(migrated: Dsns) -> AsyncIterator[Database]:
    db = Database(migrated.app, migrated.system, max_size=4)
    await db.open()
    yield db
    await db.close()
