"""Sync-pair use cases: create, read, revise with optimistic concurrency, pause, resume, remove."""

import uuid
from dataclasses import dataclass

from synitree.controlplane.sync_pairs import domain
from synitree.controlplane.sync_pairs.domain import (
    ConflictPolicy,
    DeletePolicy,
    Side,
    State,
    SyncPair,
)
from synitree.controlplane.sync_pairs.ports import SyncPairRepository, TenantScope
from synitree.shared.auth import Principal
from synitree.shared.clock import Clock
from synitree.shared.errors import (
    ConflictError,
    NotFoundError,
    PreconditionFailedError,
    ValidationFailedError,
)
from synitree.shared.json import JSONObject
from synitree.shared.mapping import Direction
from synitree.shared.pagination import Page, PageRequest, page_of


@dataclass(frozen=True, slots=True)
class NewSyncPair:
    side_a: Side
    side_b: Side
    direction: Direction
    mapping: JSONObject
    conflict_policy: ConflictPolicy = ConflictPolicy.MERGE_THEN_MANUAL
    delete_policy: DeletePolicy = DeletePolicy.TOMBSTONE


@dataclass(frozen=True, slots=True)
class SyncPairChanges:
    """`None` leaves a field as it is. Sides are immutable: re-pointing would orphan sync state."""

    direction: Direction | None = None
    mapping: JSONObject | None = None
    conflict_policy: ConflictPolicy | None = None
    delete_policy: DeletePolicy | None = None


class SyncPairService:
    def __init__(self, scope: TenantScope, clock: Clock) -> None:
        self._scope = scope
        self._clock = clock

    async def create(self, principal: Principal, new: NewSyncPair) -> SyncPair:
        pair = domain.new_pair(
            principal.tenant_id,
            side_a=new.side_a,
            side_b=new.side_b,
            direction=new.direction,
            mapping=new.mapping,
            conflict_policy=new.conflict_policy,
            delete_policy=new.delete_policy,
            now=self._clock.now(),
        )
        async with self._scope(principal.tenant_id) as uow:
            if await uow.pairs.lock_tenant_and_count() >= domain.MAX_PER_TENANT:
                raise ConflictError(f"a tenant can have at most {domain.MAX_PER_TENANT} sync pairs")
            wanted = {pair.side_a.connection_id, pair.side_b.connection_id}
            missing = wanted - await uow.pairs.existing_connections(wanted)
            if missing:
                ids = ", ".join(sorted(str(m) for m in missing))
                raise ValidationFailedError(f"connection {ids} does not exist")
            if await uow.pairs.overlaps(pair.side_a, pair.side_b):
                raise ConflictError("these two sides are already paired")
            await uow.pairs.add(pair)
        return pair

    async def get(self, principal: Principal, pair_id: uuid.UUID) -> SyncPair:
        async with self._scope(principal.tenant_id) as uow:
            pair = await uow.pairs.get(pair_id)
        if pair is None:
            raise NotFoundError(f"sync pair {pair_id} does not exist")
        return pair

    async def list(self, principal: Principal, page: PageRequest) -> Page[SyncPair]:
        async with self._scope(principal.tenant_id) as uow:
            return page_of(await uow.pairs.list(page), page)

    async def update(
        self,
        principal: Principal,
        pair_id: uuid.UUID,
        expected_version: int,
        changes: SyncPairChanges,
    ) -> SyncPair:
        async with self._scope(principal.tenant_id) as uow:
            current = await _current(uow.pairs, pair_id)
            if current.version != expected_version:
                raise PreconditionFailedError("the sync pair changed since you read it")
            revised = current.revise(
                self._clock.now(),
                direction=changes.direction,
                mapping=changes.mapping,
                conflict_policy=changes.conflict_policy,
                delete_policy=changes.delete_policy,
            )
            if not await uow.pairs.update(revised, expected_version):
                raise PreconditionFailedError("the sync pair changed since you read it")
        return revised

    async def set_state(self, principal: Principal, pair_id: uuid.UUID, state: State) -> SyncPair:
        """Pausing a paused pair (or resuming an active one) is a no-op, so retries are safe."""
        async with self._scope(principal.tenant_id) as uow:
            current = await _current(uow.pairs, pair_id)
            changed = current.with_state(state, self._clock.now())
            if changed is not current and not await uow.pairs.update(changed, current.version):
                raise PreconditionFailedError("the sync pair changed concurrently; retry")
        return changed

    async def delete(self, principal: Principal, pair_id: uuid.UUID) -> None:
        async with self._scope(principal.tenant_id) as uow:
            if not await uow.pairs.delete(pair_id):
                raise NotFoundError(f"sync pair {pair_id} does not exist")


async def _current(pairs: SyncPairRepository, pair_id: uuid.UUID) -> SyncPair:
    pair = await pairs.get(pair_id)
    if pair is None:
        raise NotFoundError(f"sync pair {pair_id} does not exist")
    return pair
