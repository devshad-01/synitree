"""Tenants and API keys through the real HTTP edge and PostgreSQL."""

from collections.abc import AsyncIterator

import httpx
import pytest
from prometheus_client import CollectorRegistry
from pydantic import SecretStr

from synitree.bootstrap.roles import build_api_app
from synitree.platform.config import EncryptionKey, Settings
from synitree.platform.db.pools import Database
from synitree.platform.telemetry.metrics import HttpMetrics

OPERATOR = "o" * 40


@pytest.fixture
async def api(database: Database) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        operator_token=SecretStr(OPERATOR),
        encryption_keys=(EncryptionKey("test", bytes(32)),),
    )
    app = build_api_app(settings, HttpMetrics(CollectorRegistry()), database)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
        yield client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def provision(api: httpx.AsyncClient, name: str) -> str:
    response = await api.post("/v1/tenants", json={"name": name}, headers=bearer(OPERATOR))
    assert response.status_code == 201, response.text
    token: str = response.json()["api_key"]["token"]
    return token


async def test_operator_provisions_a_tenant_with_a_working_key(api: httpx.AsyncClient) -> None:
    response = await api.post("/v1/tenants", json={"name": "acme"}, headers=bearer(OPERATOR))
    assert response.status_code == 201
    body = response.json()
    assert body["tenant"]["name"] == "acme"
    assert body["api_key"]["token"].startswith(f"stk_{body['api_key']['prefix']}_")

    me = await api.get("/v1/tenant", headers=bearer(body["api_key"]["token"]))
    assert me.status_code == 200
    assert me.json()["id"] == body["tenant"]["id"]


@pytest.mark.parametrize(
    ("headers", "status"),
    [({}, 401), (bearer("wrong-" + "x" * 40), 401), (bearer("stk_nope"), 401)],
)
async def test_tenant_creation_needs_the_operator_token(
    api: httpx.AsyncClient, headers: dict[str, str], status: int
) -> None:
    response = await api.post("/v1/tenants", json={"name": "x"}, headers=headers)
    assert response.status_code == status
    assert response.headers["www-authenticate"] == 'Bearer realm="synitree"'


async def test_tenant_keys_cannot_create_tenants(api: httpx.AsyncClient) -> None:
    token = await provision(api, "key-holder")
    response = await api.post("/v1/tenants", json={"name": "x"}, headers=bearer(token))
    assert response.status_code == 401


async def test_key_lifecycle(api: httpx.AsyncClient) -> None:
    token = await provision(api, "lifecycle")

    created = await api.post("/v1/api-keys", json={"name": "ci"}, headers=bearer(token))
    assert created.status_code == 201
    ci = created.json()
    assert created.headers["location"] == f"/v1/api-keys/{ci['id']}"

    listing = await api.get("/v1/api-keys", params={"limit": 1}, headers=bearer(token))
    assert listing.status_code == 200
    first_page = listing.json()
    assert len(first_page["items"]) == 1
    assert "token" not in first_page["items"][0]
    rest = await api.get(
        "/v1/api-keys", params={"cursor": first_page["next_cursor"]}, headers=bearer(token)
    )
    assert [k["name"] for k in rest.json()["items"]] == ["ci"]

    assert (await api.get("/v1/tenant", headers=bearer(ci["token"]))).status_code == 200
    revoked = await api.delete(f"/v1/api-keys/{ci['id']}", headers=bearer(token))
    assert revoked.status_code == 204
    assert (await api.get("/v1/tenant", headers=bearer(ci["token"]))).status_code == 401


async def test_tenants_cannot_see_or_touch_each_others_keys(api: httpx.AsyncClient) -> None:
    acme = await provision(api, "acme-iso")
    globex = await provision(api, "globex-iso")
    theirs = (await api.post("/v1/api-keys", json={"name": "x"}, headers=bearer(globex))).json()

    listing = await api.get("/v1/api-keys", headers=bearer(acme))
    assert theirs["id"] not in {k["id"] for k in listing.json()["items"]}

    response = await api.delete(f"/v1/api-keys/{theirs['id']}", headers=bearer(acme))
    assert response.status_code == 404
    assert (await api.get("/v1/tenant", headers=bearer(theirs["token"]))).status_code == 200


async def test_bad_cursor_is_a_validation_problem(api: httpx.AsyncClient) -> None:
    token = await provision(api, "cursor")
    response = await api.get("/v1/api-keys", params={"cursor": "%%%"}, headers=bearer(token))
    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"


async def test_system_role_can_only_touch_last_used(database: Database) -> None:
    assert database.system is not None
    async with database.system.connection() as conn:
        with pytest.raises(Exception, match="permission denied"):
            await conn.execute("UPDATE api_keys SET name = 'renamed'")


async def test_rate_limits_answer_429_with_retry_after(database: Database) -> None:
    settings = Settings(
        operator_token=SecretStr(OPERATOR),
        encryption_keys=(EncryptionKey("test", bytes(32)),),
        rate_limit_per_key="2/60",
        rate_limit_per_tenant="",
    )
    app = build_api_app(settings, HttpMetrics(CollectorRegistry()), database)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        token = await provision(client, "rate-limited")
        first = await client.get("/v1/tenant", headers=bearer(token))
        assert first.headers["ratelimit-policy"] == '"key";q=2;w=60'
        assert first.headers["ratelimit"].startswith('"key";r=1;')
        await client.get("/v1/tenant", headers=bearer(token))
        limited = await client.get("/v1/tenant", headers=bearer(token))
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) == 30
