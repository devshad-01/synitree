"""Connection pools, one per database role (ADR-0008).

`app` runs as `synitree_app` (RLS enforced). `system` runs as `synitree_system`, which bypasses RLS
but is granted only the few cross-tenant tables it needs (API-key lookup, outbox claiming).
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

READY_TIMEOUT_SECONDS = 2.0


class Database:
    def __init__(self, app_dsn: str, system_dsn: str | None, max_size: int) -> None:
        self.app = _pool(app_dsn, "app", max_size)
        self.system = _pool(system_dsn, "system", max_size) if system_dsn else None

    async def open(self) -> None:
        await self.app.open(wait=True)
        if self.system is not None:
            await self.system.open(wait=True)

    async def close(self) -> None:
        await self.app.close()
        if self.system is not None:
            await self.system.close()

    async def ping(self) -> bool:
        try:
            async with asyncio.timeout(READY_TIMEOUT_SECONDS), self.app.connection() as conn:
                await conn.execute("SELECT 1")
        except Exception:  # noqa: BLE001 - readiness reports any failure as "not ready"
            return False
        return True


@asynccontextmanager
async def lifespan(db: Database) -> AsyncIterator[Database]:
    await db.open()
    try:
        yield db
    finally:
        await db.close()


def _pool(dsn: str, name: str, max_size: int) -> AsyncConnectionPool[AsyncConnection]:
    return AsyncConnectionPool(
        dsn,
        name=f"synitree-{name}",
        min_size=1,
        max_size=max_size,
        open=False,
        timeout=5.0,
        kwargs={"application_name": f"synitree-{name}"},
        check=AsyncConnectionPool.check_connection,
    )
