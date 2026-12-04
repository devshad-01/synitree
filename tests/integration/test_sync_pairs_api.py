"""Sync pairs through the HTTP edge and PostgreSQL, including the database-level guarantees."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import psycopg
import pytest
from prometheus_client import CollectorRegistry
from pydantic import SecretStr

from synitree.bootstrap.roles import build_api_app
from synitree.controlplane.sync_pairs import domain
from synitree.platform.config import EncryptionKey, Settings
from synitree.platform.db.pools import Database
from synitree.platform.db.unit_of_work import TenantUnitOfWork
from synitree.platform.telemetry.metrics import HttpMetrics
from synitree.shared.ids import TenantId
from tests.conftest import Dsns

OPERATOR = "o" * 40
MAPPING = {"fields": [{"a": "title", "b": "subject"}]}


@pytest.fixture
async def api(database: Database) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        operator_token=SecretStr(OPERATOR), encryption_keys=(EncryptionKey("t", bytes(32)),)
    )
    app = build_api_app(settings, HttpMetrics(CollectorRegistry()), database)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        yield client


class Tenant:
    def __init__(self, api: httpx.AsyncClient, tenant_id: str, token: str) -> None:
        self.api, self.id = api, tenant_id
        self.auth = {"Authorization": f"Bearer {token}"}

    async def connection(self, name: str) -> str:
        response = await self.api.post(
            "/v1/connections",
            json={
                "name": name,
                "connector": "gitea",
                "base_url": "https://93.184.216.34",
                "credentials": {"token": "t"},
            },
            headers=self.auth,
        )
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    async def create_pair(self, a: str, b: str, **overrides: Any) -> httpx.Response:
        body = {
            "side_a": {"connection_id": a, "entity": "issue"},
            "side_b": {"connection_id": b, "entity": "user_story"},
            "direction": "both",
            "mapping": MAPPING,
        } | overrides
        return await self.api.post("/v1/sync-pairs", json=body, headers=self.auth)


async def new_tenant(api: httpx.AsyncClient, name: str) -> Tenant:
    body = (
        await api.post(
            "/v1/tenants", json={"name": name}, headers={"Authorization": f"Bearer {OPERATOR}"}
        )
    ).json()
    return Tenant(api, body["tenant"]["id"], body["api_key"]["token"])


async def test_create_and_read(api: httpx.AsyncClient) -> None:
    t = await new_tenant(api, "pairs-create")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    response = await t.create_pair(a, b)
    assert response.status_code == 201, response.text
    body = response.json()
    assert response.headers["etag"] == '"1"'
    assert body["state"] == "active"
    assert body["conflict_policy"] == "merge_then_manual"
    assert body["delete_policy"] == "tombstone"

    fetched = await api.get(f"/v1/sync-pairs/{body['id']}", headers=t.auth)
    assert fetched.json() == body


async def test_invalid_mapping_reports_each_issue_by_location(api: httpx.AsyncClient) -> None:
    t = await new_tenant(api, "pairs-mapping")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    response = await t.create_pair(
        a, b, mapping={"fields": [{"a": "title", "b": "subject", "transform": "lower"}]}
    )
    assert response.status_code == 422
    problem = response.json()
    assert problem["detail"] == "the mapping is invalid"
    assert problem["errors"][0]["location"] == ["body", "mapping", "fields", 0, "transform"]


async def test_unknown_and_foreign_connections_are_refused(api: httpx.AsyncClient) -> None:
    mine = await new_tenant(api, "pairs-mine")
    theirs = await new_tenant(api, "pairs-theirs")
    a = await mine.connection("gitea")
    foreign = await theirs.connection("gitea")

    for other in (str(uuid.uuid4()), foreign):
        response = await mine.create_pair(a, other)
        assert response.status_code == 422
        assert "does not exist" in response.json()["detail"]


async def test_composite_foreign_key_blocks_cross_tenant_references(
    api: httpx.AsyncClient, database: Database
) -> None:
    """Even with the service check bypassed, the database refuses another tenant's connection."""
    mine = await new_tenant(api, "pairs-fk-mine")
    theirs = await new_tenant(api, "pairs-fk-theirs")
    a = await mine.connection("gitea")
    foreign = await theirs.connection("gitea")

    async def raw_insert() -> None:
        async with TenantUnitOfWork(database.app, TenantId(uuid.UUID(mine.id))) as uow:
            await uow.connection.execute(
                """
                INSERT INTO sync_pairs (id, tenant_id, side_a, entity_a, side_b, entity_b,
                    direction, mapping, conflict_policy, delete_policy, state, version,
                    created_at, updated_at)
                VALUES (%s, %s, %s, 'issue', %s, 'issue', 'both', '{}', 'prefer_a', 'ignore',
                    'active', 1, now(), now())
                """,
                (uuid.uuid4(), mine.id, a, foreign),
            )

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        await raw_insert()


async def test_the_same_sides_cannot_be_paired_twice_in_either_order(
    api: httpx.AsyncClient,
) -> None:
    t = await new_tenant(api, "pairs-dupe")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    assert (await t.create_pair(a, b)).status_code == 201
    assert (await t.create_pair(a, b)).status_code == 409
    reversed_pair = await t.create_pair(
        b,
        a,
        side_a={"connection_id": b, "entity": "user_story"},
        side_b={"connection_id": a, "entity": "issue"},
    )
    assert reversed_pair.status_code == 409


async def test_pause_and_resume_are_idempotent(api: httpx.AsyncClient) -> None:
    t = await new_tenant(api, "pairs-state")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    pair_id = (await t.create_pair(a, b)).json()["id"]

    paused = await api.post(f"/v1/sync-pairs/{pair_id}:pause", headers=t.auth)
    assert (paused.json()["state"], paused.headers["etag"]) == ("paused", '"2"')
    again = await api.post(f"/v1/sync-pairs/{pair_id}:pause", headers=t.auth)
    assert again.headers["etag"] == '"2"'
    resumed = await api.post(f"/v1/sync-pairs/{pair_id}:resume", headers=t.auth)
    assert (resumed.json()["state"], resumed.headers["etag"]) == ("active", '"3"')


async def test_update_rechecks_the_mapping_against_the_new_direction(
    api: httpx.AsyncClient,
) -> None:
    t = await new_tenant(api, "pairs-update")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    lossy = {"fields": [{"a": "title", "b": "subject", "transform": "lower"}]}
    pair_id = (await t.create_pair(a, b, direction="a_to_b", mapping=lossy)).json()["id"]
    url = f"/v1/sync-pairs/{pair_id}"

    assert (await api.patch(url, json={"direction": "both"}, headers=t.auth)).status_code == 428
    bad = await api.patch(url, json={"direction": "both"}, headers=t.auth | {"If-Match": '"1"'})
    assert bad.status_code == 422
    ok = await api.patch(
        url, json={"conflict_policy": "prefer_b"}, headers=t.auth | {"If-Match": '"1"'}
    )
    assert (ok.status_code, ok.headers["etag"]) == (200, '"2"')
    assert ok.json()["direction"] == "a_to_b"


async def test_a_connection_in_use_cannot_be_deleted(api: httpx.AsyncClient) -> None:
    t = await new_tenant(api, "pairs-in-use")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    pair_id = (await t.create_pair(a, b)).json()["id"]

    blocked = await api.delete(f"/v1/connections/{a}", headers=t.auth)
    assert blocked.status_code == 409
    assert (await api.delete(f"/v1/sync-pairs/{pair_id}", headers=t.auth)).status_code == 204
    assert (await api.delete(f"/v1/connections/{a}", headers=t.auth)).status_code == 204


async def test_other_tenants_get_404(api: httpx.AsyncClient) -> None:
    owner = await new_tenant(api, "pairs-owner")
    intruder = await new_tenant(api, "pairs-intruder")
    a, b = await owner.connection("gitea"), await owner.connection("taiga")
    pair_id = (await owner.create_pair(a, b)).json()["id"]
    url = f"/v1/sync-pairs/{pair_id}"

    assert (await api.get(url, headers=intruder.auth)).status_code == 404
    assert (await api.post(f"{url}:pause", headers=intruder.auth)).status_code == 404
    assert (await api.delete(url, headers=intruder.auth)).status_code == 404
    assert (await api.get("/v1/sync-pairs", headers=intruder.auth)).json()["items"] == []


async def test_per_tenant_limit(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(domain, "MAX_PER_TENANT", 1)
    t = await new_tenant(api, "pairs-limit")
    a, b, c = await t.connection("a"), await t.connection("b"), await t.connection("c")
    assert (await t.create_pair(a, b)).status_code == 201
    response = await t.create_pair(a, c)
    assert response.status_code == 409
    assert "at most 1" in response.json()["detail"]


async def test_deleting_a_tenant_cascades_through_pairs(
    api: httpx.AsyncClient, migrated: Dsns
) -> None:
    t = await new_tenant(api, "pairs-cascade")
    a, b = await t.connection("gitea"), await t.connection("taiga")
    assert (await t.create_pair(a, b)).status_code == 201

    with psycopg.connect(migrated.owner) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, false)", (t.id,))
        conn.execute("DELETE FROM tenants WHERE id = %s", (t.id,))
        remaining = conn.execute(
            "SELECT (SELECT count(*) FROM connections) + (SELECT count(*) FROM sync_pairs)"
        ).fetchone()
    assert remaining == (0,)
