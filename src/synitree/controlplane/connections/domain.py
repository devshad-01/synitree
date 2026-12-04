"""Connections: a tenant's configured link to one external system."""

import datetime as dt
import json
import re
import uuid
from dataclasses import dataclass, field, replace

from synitree.shared.errors import ValidationFailedError
from synitree.shared.ids import TenantId
from synitree.shared.json import JSONObject
from synitree.shared.sealed import Sealed

NAME_MAX = 100
URL_MAX = 2048
CONFIG_MAX_BYTES = 16_384
CREDENTIAL_FIELDS_MAX = 20
CREDENTIAL_KEY_MAX = 64
CREDENTIAL_VALUE_MAX = 4096
MAX_PER_TENANT = 100

_CONNECTOR = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")

type Credentials = dict[str, str]


@dataclass(frozen=True, slots=True)
class Connection:
    id: uuid.UUID
    tenant_id: TenantId
    name: str
    connector: str
    base_url: str
    config: JSONObject
    credentials: Sealed = field(repr=False)
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    def revise(
        self,
        now: dt.datetime,
        *,
        name: str | None = None,
        base_url: str | None = None,
        config: JSONObject | None = None,
        credentials: Sealed | None = None,
    ) -> Connection:
        return replace(
            self,
            name=validate_name(name) if name is not None else self.name,
            base_url=validate_url(base_url) if base_url is not None else self.base_url,
            config=validate_config(config) if config is not None else self.config,
            credentials=credentials or self.credentials,
            version=self.version + 1,
            updated_at=now,
        )


def validate_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ValidationFailedError(f"connection name must be 1-{NAME_MAX} characters")
    return name


def validate_connector(connector: str) -> str:
    if not _CONNECTOR.fullmatch(connector):
        raise ValidationFailedError("connector must be a lowercase identifier, e.g. 'gitea'")
    return connector


def validate_url(url: str) -> str:
    url = url.strip()
    if not url or len(url) > URL_MAX:
        raise ValidationFailedError(f"base_url must be 1-{URL_MAX} characters")
    return url.rstrip("/")


def validate_config(config: JSONObject) -> JSONObject:
    if len(json.dumps(config, separators=(",", ":"))) > CONFIG_MAX_BYTES:
        raise ValidationFailedError(f"config must serialise to at most {CONFIG_MAX_BYTES} bytes")
    return config


def encode_credentials(credentials: Credentials) -> bytes:
    if not 1 <= len(credentials) <= CREDENTIAL_FIELDS_MAX:
        raise ValidationFailedError(f"credentials must have 1-{CREDENTIAL_FIELDS_MAX} fields")
    for key, value in credentials.items():
        if not 1 <= len(key) <= CREDENTIAL_KEY_MAX or len(value) > CREDENTIAL_VALUE_MAX:
            raise ValidationFailedError("credential field names or values are too long")
    return json.dumps(credentials, sort_keys=True, separators=(",", ":")).encode()


def credentials_context(tenant_id: TenantId, connection_id: uuid.UUID) -> bytes:
    """Associated data: a sealed blob copied to another row or tenant won't decrypt."""
    return f"synitree/connection-credentials/{tenant_id}/{connection_id}".encode()
