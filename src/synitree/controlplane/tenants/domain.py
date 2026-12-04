"""Tenants: the isolation boundary every other record belongs to."""

import datetime as dt
import uuid
from dataclasses import dataclass

from synitree.shared.errors import ValidationFailedError
from synitree.shared.ids import TenantId

NAME_MAX = 200


@dataclass(frozen=True, slots=True)
class Tenant:
    id: TenantId
    name: str
    created_at: dt.datetime
    updated_at: dt.datetime


def new_tenant(name: str, now: dt.datetime) -> Tenant:
    name = name.strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ValidationFailedError(f"tenant name must be 1-{NAME_MAX} characters")
    return Tenant(id=TenantId(uuid.uuid7()), name=name, created_at=now, updated_at=now)
