"""Tenant use cases: provision a tenant with its first key, and read the caller's tenant."""

from synitree.controlplane.api_keys import domain as keys
from synitree.controlplane.api_keys.domain import IssuedKey
from synitree.controlplane.tenants.domain import Tenant, new_tenant
from synitree.controlplane.tenants.ports import TenantScope
from synitree.shared.auth import Principal
from synitree.shared.clock import Clock
from synitree.shared.errors import NotFoundError


class TenantService:
    def __init__(self, scope: TenantScope, clock: Clock) -> None:
        self._scope = scope
        self._clock = clock

    async def provision(self, name: str, key_name: str) -> tuple[Tenant, IssuedKey]:
        """Creates the tenant and its first API key atomically, so no tenant is ever unreachable."""
        now = self._clock.now()
        tenant = new_tenant(name, now)
        issued = keys.issue(tenant.id, key_name, now)
        # Scoped to the id we just generated: the RLS policy's WITH CHECK admits exactly this row.
        async with self._scope(tenant.id) as uow:
            await uow.tenants.add(tenant)
            await uow.keys.add(issued.key)
        return tenant, issued

    async def current(self, principal: Principal) -> Tenant:
        async with self._scope(principal.tenant_id) as uow:
            tenant = await uow.tenants.current()
        if tenant is None:
            raise NotFoundError("tenant does not exist")
        return tenant
