"""What the sync-pair use cases need from the outside world."""

import uuid
from collections.abc import Callable, Iterable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from synitree.controlplane.sync_pairs.domain import Side, SyncPair
from synitree.shared.ids import TenantId
from synitree.shared.pagination import PageRequest


class SyncPairRepository(Protocol):
    async def lock_tenant_and_count(self) -> int: ...

    async def existing_connections(self, ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
        """Which of these connection ids exist in the current tenant."""
        ...

    async def overlaps(self, side_a: Side, side_b: Side) -> bool:
        """Whether these two sides are already paired, in either order."""
        ...

    async def add(self, pair: SyncPair) -> None: ...

    async def get(self, pair_id: uuid.UUID) -> SyncPair | None: ...

    async def list(self, page: PageRequest) -> list[SyncPair]: ...

    async def update(self, pair: SyncPair, expected_version: int) -> bool: ...

    async def delete(self, pair_id: uuid.UUID) -> bool: ...


class SyncPairsUnitOfWork(Protocol):
    @property
    def pairs(self) -> SyncPairRepository: ...


TenantScope = Callable[[TenantId], AbstractAsyncContextManager[SyncPairsUnitOfWork]]
