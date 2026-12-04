"""API-key use cases: issue, list, revoke, and authenticate a bearer token."""

import uuid

from synitree.controlplane.api_keys import domain
from synitree.controlplane.api_keys.domain import ApiKey, IssuedKey
from synitree.controlplane.api_keys.ports import SystemScope, TenantScope
from synitree.shared.auth import Principal
from synitree.shared.clock import Clock
from synitree.shared.errors import NotFoundError, UnauthenticatedError
from synitree.shared.ids import TenantId
from synitree.shared.pagination import Page, PageRequest, page_of


class ApiKeyService:
    def __init__(self, tenant_scope: TenantScope, clock: Clock) -> None:
        self._scope = tenant_scope
        self._clock = clock

    async def issue(self, principal: Principal, name: str) -> IssuedKey:
        issued = domain.issue(principal.tenant_id, name, self._clock.now())
        async with self._scope(principal.tenant_id) as uow:
            await uow.keys.add(issued.key)
        return issued

    async def list(self, principal: Principal, page: PageRequest) -> Page[ApiKey]:
        async with self._scope(principal.tenant_id) as uow:
            return page_of(await uow.keys.list(page), page)

    async def revoke(self, principal: Principal, key_id: uuid.UUID) -> None:
        async with self._scope(principal.tenant_id) as uow:
            if not await uow.keys.revoke(key_id, self._clock.now()):
                raise NotFoundError(f"api key {key_id} does not exist")


class Authenticator:
    def __init__(self, system_scope: SystemScope, clock: Clock) -> None:
        self._scope = system_scope
        self._clock = clock

    async def authenticate(self, token: str) -> Principal:
        prefix = domain.prefix_of(token)
        now = self._clock.now()
        async with self._scope() as uow:
            key = await uow.lookup.by_prefix(prefix)
            # One error for every failure, so a caller can't tell which part was wrong.
            if key is None or key.revoked or not key.matches(token):
                raise UnauthenticatedError("invalid credentials")
            if key.needs_touch(now):
                await uow.lookup.touch(key.id, now)
        return Principal(tenant_id=TenantId(key.tenant_id), api_key_id=key.id)
