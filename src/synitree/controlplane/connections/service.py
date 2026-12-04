"""Connection use cases: register, read, update with optimistic concurrency, remove."""

import uuid
from dataclasses import dataclass, field

from synitree.controlplane.connections import domain
from synitree.controlplane.connections.domain import Connection, Credentials
from synitree.controlplane.connections.ports import CredentialCipher, TenantScope, UrlGuard
from synitree.shared.auth import Principal
from synitree.shared.clock import Clock
from synitree.shared.errors import ConflictError, NotFoundError, PreconditionFailedError
from synitree.shared.json import JSONObject
from synitree.shared.pagination import Page, PageRequest, page_of
from synitree.shared.sealed import Sealed


@dataclass(frozen=True, slots=True)
class NewConnection:
    name: str
    connector: str
    base_url: str
    credentials: Credentials = field(repr=False)
    config: JSONObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConnectionChanges:
    """`None` leaves a field as it is."""

    name: str | None = None
    base_url: str | None = None
    config: JSONObject | None = None
    credentials: Credentials | None = field(default=None, repr=False)


class ConnectionService:
    def __init__(
        self, scope: TenantScope, cipher: CredentialCipher, urls: UrlGuard, clock: Clock
    ) -> None:
        self._scope = scope
        self._cipher = cipher
        self._urls = urls
        self._clock = clock

    async def create(self, principal: Principal, new: NewConnection) -> Connection:
        base_url = domain.validate_url(new.base_url)
        await self._urls.check_url(base_url)
        now = self._clock.now()
        connection_id = uuid.uuid7()
        connection = Connection(
            id=connection_id,
            tenant_id=principal.tenant_id,
            name=domain.validate_name(new.name),
            connector=domain.validate_connector(new.connector),
            base_url=base_url,
            config=domain.validate_config(new.config),
            credentials=self._seal(principal, connection_id, new.credentials),
            version=1,
            created_at=now,
            updated_at=now,
        )
        async with self._scope(principal.tenant_id) as uow:
            if await uow.connections.lock_tenant_and_count() >= domain.MAX_PER_TENANT:
                raise ConflictError(
                    f"a tenant can have at most {domain.MAX_PER_TENANT} connections"
                )
            await uow.connections.add(connection)
        return connection

    async def get(self, principal: Principal, connection_id: uuid.UUID) -> Connection:
        async with self._scope(principal.tenant_id) as uow:
            connection = await uow.connections.get(connection_id)
        if connection is None:
            raise NotFoundError(f"connection {connection_id} does not exist")
        return connection

    async def list(self, principal: Principal, page: PageRequest) -> Page[Connection]:
        async with self._scope(principal.tenant_id) as uow:
            return page_of(await uow.connections.list(page), page)

    async def update(
        self,
        principal: Principal,
        connection_id: uuid.UUID,
        expected_version: int,
        changes: ConnectionChanges,
    ) -> Connection:
        if changes.base_url is not None:
            await self._urls.check_url(domain.validate_url(changes.base_url))
        sealed = (
            self._seal(principal, connection_id, changes.credentials)
            if changes.credentials is not None
            else None
        )
        async with self._scope(principal.tenant_id) as uow:
            current = await uow.connections.get(connection_id)
            if current is None:
                raise NotFoundError(f"connection {connection_id} does not exist")
            if current.version != expected_version:
                raise PreconditionFailedError("the connection changed since you read it")
            revised = current.revise(
                self._clock.now(),
                name=changes.name,
                base_url=changes.base_url,
                config=changes.config,
                credentials=sealed,
            )
            if not await uow.connections.update(revised, expected_version):
                raise PreconditionFailedError("the connection changed since you read it")
        return revised

    async def delete(self, principal: Principal, connection_id: uuid.UUID) -> None:
        async with self._scope(principal.tenant_id) as uow:
            if not await uow.connections.delete(connection_id):
                raise NotFoundError(f"connection {connection_id} does not exist")

    def _seal(
        self, principal: Principal, connection_id: uuid.UUID, credentials: Credentials
    ) -> Sealed:
        context = domain.credentials_context(principal.tenant_id, connection_id)
        return self._cipher.seal(domain.encode_credentials(credentials), context)
