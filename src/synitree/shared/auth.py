"""Who is calling: produced by authentication, consumed by tenant-scoped use cases."""

import uuid
from dataclasses import dataclass

from synitree.shared.ids import TenantId


@dataclass(frozen=True, slots=True)
class Principal:
    tenant_id: TenantId
    api_key_id: uuid.UUID
