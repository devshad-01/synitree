"""The control plane's exit criteria, against the real process:

create a key, then connections, then a sync pair, all through the API; another tenant is refused at
every step; credentials in the database are unreadable without the encryption key.
"""

import uuid

import httpx
import psycopg

from synitree.controlplane.connections import domain
from synitree.platform.config import EncryptionKey
from synitree.platform.crypto.envelope import Keyring
from synitree.shared.ids import TenantId
from synitree.shared.sealed import Sealed
from tests.conftest import Dsns
from tests.e2e.conftest import ENCRYPTION_KEY, OPERATOR_TOKEN, Server


def provision(client: httpx.Client, name: str) -> tuple[str, dict[str, str]]:
    response = client.post(
        "/v1/tenants", json={"name": name}, headers={"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return body["tenant"]["id"], {"Authorization": f"Bearer {body['api_key']['token']}"}


def connection(client: httpx.Client, auth: dict[str, str], name: str, secret: str) -> str:
    response = client.post(
        "/v1/connections",
        json={
            "name": name,
            "connector": name,
            "base_url": "https://93.184.216.34",
            "credentials": {"token": secret},
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_key_then_connections_then_pair(server: Server, migrated: Dsns) -> None:
    with httpx.Client(base_url=server.api, timeout=10) as client:
        tenant_id, bootstrap = provision(client, "e2e-acme")

        issued = client.post("/v1/api-keys", json={"name": "automation"}, headers=bootstrap)
        assert issued.status_code == 201
        auth = {"Authorization": f"Bearer {issued.json()['token']}"}

        gitea = connection(client, auth, "gitea", "gitea-secret-token")
        taiga = connection(client, auth, "taiga", "taiga-secret-token")

        pair = client.post(
            "/v1/sync-pairs",
            json={
                "side_a": {"connection_id": gitea, "entity": "issue"},
                "side_b": {"connection_id": taiga, "entity": "user_story"},
                "direction": "both",
                "mapping": {
                    "fields": [
                        {"a": "title", "b": "subject"},
                        {"a": "state", "b": "status", "values": {"open": "New", "closed": "Done"}},
                    ]
                },
            },
            headers=auth,
        )
        assert pair.status_code == 201, pair.text
        pair_id = pair.json()["id"]
        assert client.post(f"/v1/sync-pairs/{pair_id}:pause", headers=auth).json()["state"] == (
            "paused"
        )

        # Another tenant is refused at every step, without learning that anything exists.
        _, intruder = provision(client, "e2e-intruder")
        for path in (f"/v1/connections/{gitea}", f"/v1/sync-pairs/{pair_id}"):
            assert client.get(path, headers=intruder).status_code == 404
        assert client.get("/v1/connections", headers=intruder).json()["items"] == []
        foreign_pair = client.post(
            "/v1/sync-pairs",
            json={
                "side_a": {"connection_id": gitea, "entity": "issue"},
                "side_b": {"connection_id": taiga, "entity": "user_story"},
                "direction": "both",
                "mapping": {"fields": [{"a": "title", "b": "subject"}]},
            },
            headers=intruder,
        )
        assert foreign_pair.status_code == 422

    # Credentials are ciphertext at rest; only the right key and row context open them.
    with psycopg.connect(migrated.owner) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant_id,))
        rows = conn.execute(
            "SELECT id, credentials, credentials_key_id FROM connections ORDER BY name"
        ).fetchall()
    assert len(rows) == 2
    ring = Keyring([EncryptionKey("e2e", ENCRYPTION_KEY)])
    for connection_id, blob, key_id in rows:
        assert b"secret-token" not in blob
        context = domain.credentials_context(TenantId(uuid.UUID(tenant_id)), connection_id)
        assert b"secret-token" in ring.open(Sealed(key_id, blob), context)
