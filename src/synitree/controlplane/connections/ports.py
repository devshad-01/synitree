"""What the connection use cases need from the outside world."""

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from synitree.controlplane.connections.domain import Connection
from synitree.shared.ids import TenantId
from synitree.shared.pagination import PageRequest
from synitree.shared.sealed import Sealed


class ConnectionRepository(Protocol):
    async def lock_tenant_and_count(self) -> int:
        """Serialises creations per tenant, so the per-tenant limit is exact under concurrency."""
        ...

    async def add(self, connection: Connection) -> None: ...

    async def get(self, connection_id: uuid.UUID) -> Connection | None: ...

    async def list(self, page: PageRequest) -> list[Connection]: ...

    async def update(self, connection: Connection, expected_version: int) -> bool:
        """Writes only if the stored version is still `expected_version`."""
        ...

    async def delete(self, connection_id: uuid.UUID) -> bool: ...


class ConnectionsUnitOfWork(Protocol):
    @property
    def connections(self) -> ConnectionRepository: ...


class CredentialCipher(Protocol):
    def seal(self, plaintext: bytes, context: bytes) -> Sealed: ...


class UrlGuard(Protocol):
    async def check_url(self, url: str) -> None:
        """Raises `ValidationFailedError` if Synitree must not call this URL."""
        ...


TenantScope = Callable[[TenantId], AbstractAsyncContextManager[ConnectionsUnitOfWork]]
