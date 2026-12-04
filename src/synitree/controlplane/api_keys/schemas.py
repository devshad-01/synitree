"""HTTP representations of API keys."""

import datetime as dt
import uuid

from pydantic import BaseModel, Field

from synitree.controlplane.api_keys.domain import NAME_MAX, ApiKey, IssuedKey


class CreateApiKey(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX)


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: dt.datetime
    last_used_at: dt.datetime | None
    revoked_at: dt.datetime | None

    @classmethod
    def of(cls, key: ApiKey) -> ApiKeyOut:
        return cls(
            id=key.id,
            name=key.name,
            prefix=key.prefix,
            created_at=key.created_at,
            last_used_at=key.last_used_at,
            revoked_at=key.revoked_at,
        )


class IssuedApiKeyOut(ApiKeyOut):
    token: str = Field(description="The full key. Shown once; it can't be retrieved again.")

    @classmethod
    def issued(cls, issued: IssuedKey) -> IssuedApiKeyOut:
        return cls(**ApiKeyOut.of(issued.key).model_dump(), token=issued.token)


class ApiKeyPage(BaseModel):
    items: list[ApiKeyOut]
    next_cursor: str | None
