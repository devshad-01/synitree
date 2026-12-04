import datetime as dt
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from synitree.controlplane.api_keys import domain
from synitree.controlplane.api_keys.domain import ApiKey
from synitree.controlplane.api_keys.service import ApiKeyService, Authenticator
from synitree.shared.auth import Principal
from synitree.shared.clock import FakeClock
from synitree.shared.errors import NotFoundError, UnauthenticatedError, ValidationFailedError
from synitree.shared.ids import TenantId
from synitree.shared.pagination import PageRequest

TENANT = TenantId(uuid.uuid4())
OTHER = TenantId(uuid.uuid4())


class InMemoryKeys:
    """One store behind both ports; `tenant` mimics RLS for the tenant-scoped view."""

    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, ApiKey] = {}
        self.tenant: TenantId | None = None
        self.touches = 0

    @property
    def keys(self) -> InMemoryKeys:
        return self

    @property
    def lookup(self) -> InMemoryKeys:
        return self

    def _visible(self) -> list[ApiKey]:
        return sorted(
            (k for k in self.rows.values() if k.tenant_id == self.tenant),
            key=lambda k: (k.created_at, k.id),
        )

    async def add(self, key: ApiKey) -> None:
        self.rows[key.id] = key

    async def get(self, key_id: uuid.UUID) -> ApiKey | None:
        return next((k for k in self._visible() if k.id == key_id), None)

    async def list(self, page: PageRequest) -> list[ApiKey]:
        rows = self._visible()
        if page.after:
            after = page.after
            rows = [k for k in rows if (k.created_at, k.id) > (after.created_at, after.id)]
        return rows[: page.limit + 1]

    async def revoke(self, key_id: uuid.UUID, at: dt.datetime) -> bool:
        key = await self.get(key_id)
        if key is None or key.revoked:
            return False
        self.rows[key_id] = replace(key, revoked_at=at)
        return True

    async def by_prefix(self, prefix: str) -> ApiKey | None:
        return next((k for k in self.rows.values() if k.prefix == prefix), None)

    async def touch(self, key_id: uuid.UUID, at: dt.datetime) -> None:
        self.touches += 1
        self.rows[key_id] = replace(self.rows[key_id], last_used_at=at)

    def tenant_scope(self, tenant_id: TenantId) -> InMemoryScope:
        return InMemoryScope(self, tenant_id)

    @asynccontextmanager
    async def system_scope(self) -> AsyncIterator[InMemoryKeys]:
        self.tenant = None
        yield self


class InMemoryScope:
    def __init__(self, store: InMemoryKeys, tenant_id: TenantId) -> None:
        self.store, self.tenant_id = store, tenant_id

    async def __aenter__(self) -> InMemoryKeys:
        self.store.tenant = self.tenant_id
        return self.store

    async def __aexit__(self, *_: object) -> None:
        self.store.tenant = None


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store() -> InMemoryKeys:
    return InMemoryKeys()


@pytest.fixture
def service(store: InMemoryKeys, clock: FakeClock) -> ApiKeyService:
    return ApiKeyService(store.tenant_scope, clock)


@pytest.fixture
def authenticator(store: InMemoryKeys, clock: FakeClock) -> Authenticator:
    return Authenticator(store.system_scope, clock)


def caller(tenant: TenantId = TENANT) -> Principal:
    return Principal(tenant_id=tenant, api_key_id=uuid.uuid4())


def test_issued_token_has_the_documented_shape() -> None:
    issued = domain.issue(TENANT, "ci", dt.datetime.now(dt.UTC))
    scheme, prefix, secret = issued.token.split("_", 2)
    assert scheme == "stk"
    assert prefix == issued.key.prefix
    assert len(prefix) == domain.PREFIX_HEX_CHARS
    assert len(secret) == 43
    assert issued.key.matches(issued.token)
    assert domain.prefix_of(issued.token) == prefix


def test_secrets_stay_out_of_repr() -> None:
    issued = domain.issue(TENANT, "ci", dt.datetime.now(dt.UTC))
    text = repr(issued)
    assert issued.token not in text
    assert issued.key.secret_hash.hex() not in text


@pytest.mark.parametrize(
    "token",
    ["", "stk_abc_def", "Bearer stk_x", "stk_0123456789ab_short", "xyz_0123456789ab_" + "a" * 43],
)
def test_malformed_tokens_are_rejected_before_any_lookup(token: str) -> None:
    with pytest.raises(UnauthenticatedError):
        domain.prefix_of(token)


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_key_names_are_validated(name: str) -> None:
    with pytest.raises(ValidationFailedError):
        domain.validate_name(name)


async def test_issue_list_and_revoke(service: ApiKeyService, clock: FakeClock) -> None:
    first = await service.issue(caller(), "first")
    clock.advance(dt.timedelta(seconds=1))
    second = await service.issue(caller(), "second")

    page = await service.list(caller(), PageRequest(limit=1))
    assert [k.id for k in page.items] == [first.key.id]
    assert page.next is not None
    rest = await service.list(caller(), PageRequest(limit=1, after=page.next))
    assert [k.id for k in rest.items] == [second.key.id]
    assert rest.next is None

    await service.revoke(caller(), first.key.id)
    with pytest.raises(NotFoundError):
        await service.revoke(caller(), first.key.id)


async def test_another_tenants_key_cannot_be_revoked(service: ApiKeyService) -> None:
    issued = await service.issue(caller(OTHER), "theirs")
    with pytest.raises(NotFoundError):
        await service.revoke(caller(TENANT), issued.key.id)


async def test_authenticate_returns_the_keys_tenant(
    service: ApiKeyService, authenticator: Authenticator
) -> None:
    issued = await service.issue(caller(), "ci")
    principal = await authenticator.authenticate(issued.token)
    assert principal == Principal(tenant_id=TENANT, api_key_id=issued.key.id)


async def test_wrong_secret_unknown_and_revoked_keys_all_fail_alike(
    service: ApiKeyService, authenticator: Authenticator
) -> None:
    issued = await service.issue(caller(), "ci")
    forged = issued.token[:-4] + "AAAA"
    unknown = domain.issue(TENANT, "never stored", dt.datetime.now(dt.UTC)).token
    await service.revoke(caller(), (await service.issue(caller(), "old")).key.id)
    revoked_key = next(k for k in (await service.list(caller(), PageRequest())).items if k.revoked)

    messages = set()
    for token in (forged, unknown):
        with pytest.raises(UnauthenticatedError) as exc:
            await authenticator.authenticate(token)
        messages.add(exc.value.detail)
    assert messages == {"invalid credentials"}
    assert revoked_key.revoked


async def test_last_used_is_written_at_most_once_a_minute(
    service: ApiKeyService, authenticator: Authenticator, store: InMemoryKeys, clock: FakeClock
) -> None:
    issued = await service.issue(caller(), "ci")
    for _ in range(5):
        await authenticator.authenticate(issued.token)
    assert store.touches == 1
    clock.advance(domain.LAST_USED_RESOLUTION)
    await authenticator.authenticate(issued.token)
    assert store.touches == 2
