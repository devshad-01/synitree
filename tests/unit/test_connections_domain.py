import datetime as dt
import uuid

import pytest

from synitree.controlplane.connections import domain
from synitree.controlplane.connections.domain import Connection
from synitree.shared.errors import ValidationFailedError
from synitree.shared.ids import TenantId
from synitree.shared.sealed import Sealed

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def connection() -> Connection:
    return Connection(
        id=uuid.uuid4(),
        tenant_id=TenantId(uuid.uuid4()),
        name="gitea",
        connector="gitea",
        base_url="https://gitea.example.com",
        config={"owner": "acme"},
        credentials=Sealed("k1", b"blob"),
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )


def test_revise_bumps_version_and_keeps_untouched_fields() -> None:
    later = NOW + dt.timedelta(minutes=5)
    revised = connection().revise(later, name="  renamed ", base_url="https://other.example.com/")
    assert revised.name == "renamed"
    assert revised.base_url == "https://other.example.com"
    assert revised.config == {"owner": "acme"}
    assert revised.version == 2
    assert revised.updated_at == later


@pytest.mark.parametrize("connector", ["Gitea", "g", "1gitea", "gitea!", "x" * 41])
def test_connector_names_are_identifiers(connector: str) -> None:
    with pytest.raises(ValidationFailedError):
        domain.validate_connector(connector)


def test_config_size_is_bounded() -> None:
    with pytest.raises(ValidationFailedError):
        domain.validate_config({"blob": "x" * domain.CONFIG_MAX_BYTES})


@pytest.mark.parametrize(
    "credentials",
    [
        {},
        {f"k{i}": "v" for i in range(domain.CREDENTIAL_FIELDS_MAX + 1)},
        {"k" * (domain.CREDENTIAL_KEY_MAX + 1): "v"},
        {"token": "x" * (domain.CREDENTIAL_VALUE_MAX + 1)},
    ],
)
def test_credential_shape_is_bounded(credentials: dict[str, str]) -> None:
    with pytest.raises(ValidationFailedError):
        domain.encode_credentials(credentials)


def test_credentials_encode_deterministically() -> None:
    assert domain.encode_credentials({"b": "2", "a": "1"}) == b'{"a":"1","b":"2"}'


def test_context_names_tenant_and_connection() -> None:
    tenant, conn = TenantId(uuid.uuid4()), uuid.uuid4()
    context = domain.credentials_context(tenant, conn)
    assert str(tenant).encode() in context
    assert str(conn).encode() in context


def test_repr_hides_credentials() -> None:
    assert "blob" not in repr(connection())
