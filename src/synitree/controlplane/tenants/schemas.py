"""HTTP representations of tenants."""

import datetime as dt
import uuid

from pydantic import BaseModel, Field

from synitree.controlplane.api_keys.domain import NAME_MAX as KEY_NAME_MAX
from synitree.controlplane.api_keys.schemas import IssuedApiKeyOut
from synitree.controlplane.tenants.domain import NAME_MAX, Tenant


class CreateTenant(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    api_key_name: str = Field(default="default", min_length=1, max_length=KEY_NAME_MAX)


class TenantOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: dt.datetime

    @classmethod
    def of(cls, tenant: Tenant) -> TenantOut:
        return cls(id=tenant.id, name=tenant.name, created_at=tenant.created_at)


class ProvisionedTenantOut(BaseModel):
    tenant: TenantOut
    api_key: IssuedApiKeyOut
