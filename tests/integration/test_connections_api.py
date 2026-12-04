"""Connections through the HTTP edge and PostgreSQL: encryption, concurrency and isolation."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import psycopg
import pytest
from prometheus_client import CollectorRegistry
from pydantic import SecretStr

from synitree.bootstrap.roles import build_api_app
from synitree.controlplane.connections import domain
from synitree.platform.config import EncryptionKey, Settings
from synitree.platform.crypto.envelope import DecryptionError, Keyring
from synitree.platform.db.pools import Database
from synitree.platform.telemetry.metrics import HttpMetrics
from synitree.shared.ids import TenantId
from synitree.shared.sealed import Sealed
from tests.conftest import Dsns

OPERATOR = "o" * 40
KEY = EncryptionKey("test", bytes(range(32)))
PUBLIC = "https://93.184.216.34"


@pytest.fixture
async def api(database: Database) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(operator_token=SecretStr(OPERATOR), encryption_keys=(KEY,))
    app = build_api_app(settings, HttpMetrics(CollectorRegistry()), database)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        yield client


async def tenant(api: httpx.AsyncClient, name: str) -> tuple[str, dict[str, str]]:
    response = await api.post(
        "/v1/tenants", json={"name": name}, headers={"Authorization": f"Bearer {OPERATOR}"}
    )
    body = response.json()
    return body["tenant"]["id"], {"Authorization": f"Bearer {body['api_key']['token']}"}


def payload(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "gitea",
        "connector": "gitea",
        "base_url": PUBLIC,
        "config": {"owner": "acme"},
        "credentials": {"token": "s3cret-token"},
    }
    return body | overrides


async def test_create_returns_location_etag_and_no_secrets(api: httpx.AsyncClient) -> None:
    _, auth = await tenant(api, "conn-create")
    response = await api.post("/v1/connections", json=payload(), headers=auth)
    assert response.status_code == 201, response.text
    body = response.json()
    assert response.headers["etag"] == '"1"'
    assert response.headers["location"] == f"/v1/connections/{body['id']}"
    assert "credentials" not in body
    assert "s3cret-token" not in response.text


async def test_credentials_are_ciphertext_bound_to_their_row(
    api: httpx.AsyncClient, migrated: Dsns
) -> None:
    tenant_id, auth = await tenant(api, "conn-crypto")
    created = (await api.post("/v1/connections", json=payload(), headers=auth)).json()

    with psycopg.connect(migrated.owner) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant_id,))
        row = conn.execute(
            "SELECT credentials, credentials_key_id FROM connections WHERE id = %s",
            (created["id"],),
        ).fetchone()
    assert row is not None
    blob, key_id = row
    assert b"s3cret-token" not in blob
    sealed = Sealed(key_id, blob)
    ring = Keyring([KEY])
    context = domain.credentials_context(TenantId(uuid.UUID(tenant_id)), uuid.UUID(created["id"]))
    assert ring.open(sealed, context) == b'{"token":"s3cret-token"}'
    with pytest.raises(DecryptionError):
        ring.open(
            sealed, domain.credentials_context(TenantId(uuid.uuid4()), uuid.UUID(created["id"]))
        )


@pytest.mark.parametrize(
    "base_url", ["https://127.0.0.1", "https://169.254.169.254", "http://93.184.216.34"]
)
async def test_unsafe_base_urls_are_refused(api: httpx.AsyncClient, base_url: str) -> None:
    _, auth = await tenant(api, f"conn-url-{base_url}")
    response = await api.post("/v1/connections", json=payload(base_url=base_url), headers=auth)
    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"


async def test_duplicate_names_conflict(api: httpx.AsyncClient) -> None:
    _, auth = await tenant(api, "conn-dupe")
    assert (await api.post("/v1/connections", json=payload(), headers=auth)).status_code == 201
    response = await api.post("/v1/connections", json=payload(), headers=auth)
    assert response.status_code == 409


async def test_update_needs_a_current_if_match(api: httpx.AsyncClient) -> None:
    _, auth = await tenant(api, "conn-update")
    created = (await api.post("/v1/connections", json=payload(), headers=auth)).json()
    url = f"/v1/connections/{created['id']}"

    missing = await api.patch(url, json={"name": "renamed"}, headers=auth)
    assert missing.status_code == 428
    stale = await api.patch(url, json={"name": "renamed"}, headers=auth | {"If-Match": '"7"'})
    assert stale.status_code == 412
    garbage = await api.patch(url, json={"name": "renamed"}, headers=auth | {"If-Match": "nope"})
    assert garbage.status_code == 412

    ok = await api.patch(
        url,
        json={"name": "renamed", "credentials": {"token": "rotated"}},
        headers=auth | {"If-Match": '"1"'},
    )
    assert ok.status_code == 200, ok.text
    assert ok.headers["etag"] == '"2"'
    assert ok.json()["name"] == "renamed"
    assert ok.json()["config"] == {"owner": "acme"}

    replay = await api.patch(url, json={"name": "again"}, headers=auth | {"If-Match": '"1"'})
    assert replay.status_code == 412


async def test_list_pages_through_connections(api: httpx.AsyncClient) -> None:
    _, auth = await tenant(api, "conn-list")
    for name in ("a", "b", "c"):
        await api.post("/v1/connections", json=payload(name=name), headers=auth)
    first = (await api.get("/v1/connections", params={"limit": 2}, headers=auth)).json()
    rest = (
        await api.get("/v1/connections", params={"cursor": first["next_cursor"]}, headers=auth)
    ).json()
    assert [c["name"] for c in first["items"] + rest["items"]] == ["a", "b", "c"]
    assert rest["next_cursor"] is None


async def test_other_tenants_get_404_for_everything(api: httpx.AsyncClient) -> None:
    _, owner = await tenant(api, "conn-owner")
    _, intruder = await tenant(api, "conn-intruder")
    created = (await api.post("/v1/connections", json=payload(), headers=owner)).json()
    url = f"/v1/connections/{created['id']}"

    assert (await api.get(url, headers=intruder)).status_code == 404
    patch = await api.patch(url, json={"name": "x"}, headers=intruder | {"If-Match": '"1"'})
    assert patch.status_code == 404
    assert (await api.delete(url, headers=intruder)).status_code == 404
    assert (await api.get("/v1/connections", headers=intruder)).json()["items"] == []
    assert (await api.get(url, headers=owner)).status_code == 200


async def test_delete(api: httpx.AsyncClient) -> None:
    _, auth = await tenant(api, "conn-delete")
    created = (await api.post("/v1/connections", json=payload(), headers=auth)).json()
    url = f"/v1/connections/{created['id']}"
    assert (await api.delete(url, headers=auth)).status_code == 204
    assert (await api.get(url, headers=auth)).status_code == 404


async def test_per_tenant_limit(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(domain, "MAX_PER_TENANT", 2)
    _, auth = await tenant(api, "conn-limit")
    for name in ("one", "two"):
        assert (await api.post("/v1/connections", json=payload(name=name), headers=auth)).is_success
    response = await api.post("/v1/connections", json=payload(name="three"), headers=auth)
    assert response.status_code == 409
    assert "at most 2" in response.json()["detail"]
