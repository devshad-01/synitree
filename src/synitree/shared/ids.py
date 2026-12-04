"""Typed identifiers, so a tenant id can't be passed where a connection id is expected."""

import uuid
from typing import NewType

TenantId = NewType("TenantId", uuid.UUID)


def parse_tenant_id(value: str) -> TenantId:
    return TenantId(uuid.UUID(value))
