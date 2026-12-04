"""HTTP representations of connections. Credentials are write-only: they go in, never out."""

import datetime as dt
import uuid

from pydantic import BaseModel, Field, JsonValue

from synitree.controlplane.connections import domain
from synitree.controlplane.connections.domain import Connection
from synitree.controlplane.connections.service import ConnectionChanges, NewConnection

_CREDENTIALS = Field(
    description='Secret fields, e.g. `{"token": "…"}`. Encrypted at rest and never returned.',
    min_length=1,
    max_length=domain.CREDENTIAL_FIELDS_MAX,
)


class CreateConnection(BaseModel):
    name: str = Field(min_length=1, max_length=domain.NAME_MAX)
    connector: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,39}$", examples=["gitea"])
    base_url: str = Field(max_length=domain.URL_MAX, examples=["https://gitea.example.com"])
    config: dict[str, JsonValue] = Field(default_factory=dict)
    credentials: dict[str, str] = _CREDENTIALS

    def to_new(self) -> NewConnection:
        return NewConnection(
            name=self.name,
            connector=self.connector,
            base_url=self.base_url,
            config=self.config,
            credentials=self.credentials,
        )


class UpdateConnection(BaseModel):
    """Fields left out stay as they are."""

    name: str | None = Field(default=None, min_length=1, max_length=domain.NAME_MAX)
    base_url: str | None = Field(default=None, max_length=domain.URL_MAX)
    config: dict[str, JsonValue] | None = None
    credentials: dict[str, str] | None = Field(
        default=None, min_length=1, max_length=domain.CREDENTIAL_FIELDS_MAX
    )

    def to_changes(self) -> ConnectionChanges:
        return ConnectionChanges(
            name=self.name,
            base_url=self.base_url,
            config=self.config,
            credentials=self.credentials,
        )


class ConnectionOut(BaseModel):
    id: uuid.UUID
    name: str
    connector: str
    base_url: str
    config: dict[str, JsonValue]
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    @classmethod
    def of(cls, c: Connection) -> ConnectionOut:
        return cls(
            id=c.id,
            name=c.name,
            connector=c.connector,
            base_url=c.base_url,
            config=c.config,
            version=c.version,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )


class ConnectionPage(BaseModel):
    items: list[ConnectionOut]
    next_cursor: str | None
