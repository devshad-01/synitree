"""What the tenant use cases need from the outside world."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from synitree.controlplane.api_keys.domain import ApiKey
from synitree.controlplane.tenants.domain import Tenant
from synitree.shared.ids import TenantId


class TenantRepository(Protocol):
    async def add(self, tenant: Tenant) -> None: ...

    async def current(self) -> Tenant | None:
        """The tenant the unit of work is scoped to."""
        ...


class KeyWriter(Protocol):
    async def add(self, key: ApiKey) -> None: ...


class TenantUnitOfWork(Protocol):
    @property
    def tenants(self) -> TenantRepository: ...

    @property
    def keys(self) -> KeyWriter: ...


TenantScope = Callable[[TenantId], AbstractAsyncContextManager[TenantUnitOfWork]]
