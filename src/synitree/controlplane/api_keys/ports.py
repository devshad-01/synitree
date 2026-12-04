"""What the API-key use cases need from the outside world."""

import datetime as dt
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from synitree.controlplane.api_keys.domain import ApiKey
from synitree.shared.ids import TenantId
from synitree.shared.pagination import PageRequest


class ApiKeyRepository(Protocol):
    """Tenant-scoped: every call sees only the current tenant's keys."""

    async def add(self, key: ApiKey) -> None: ...

    async def get(self, key_id: uuid.UUID) -> ApiKey | None: ...

    async def list(self, page: PageRequest) -> list[ApiKey]:
        """Up to `page.limit + 1` keys in `(created_at, id)` order."""
        ...

    async def revoke(self, key_id: uuid.UUID, at: dt.datetime) -> bool: ...


class KeyLookup(Protocol):
    """Cross-tenant, read-mostly: authentication happens before a tenant is known."""

    async def by_prefix(self, prefix: str) -> ApiKey | None: ...

    async def touch(self, key_id: uuid.UUID, at: dt.datetime) -> None: ...


class ApiKeysUnitOfWork(Protocol):
    @property
    def keys(self) -> ApiKeyRepository: ...


class LookupUnitOfWork(Protocol):
    @property
    def lookup(self) -> KeyLookup: ...


TenantScope = Callable[[TenantId], AbstractAsyncContextManager[ApiKeysUnitOfWork]]
SystemScope = Callable[[], AbstractAsyncContextManager[LookupUnitOfWork]]
