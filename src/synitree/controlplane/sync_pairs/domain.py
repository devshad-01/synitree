"""Sync pairs: which entity flows between which two connections, and by what rules."""

import datetime as dt
import re
import uuid
from dataclasses import dataclass, replace
from enum import StrEnum

from synitree.shared.errors import ValidationFailedError
from synitree.shared.ids import TenantId
from synitree.shared.json import JSONObject
from synitree.shared.mapping import Direction, parse_mapping

MAX_PER_TENANT = 200

_ENTITY = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


class ConflictPolicy(StrEnum):
    MERGE_THEN_MANUAL = "merge_then_manual"
    PREFER_A = "prefer_a"
    PREFER_B = "prefer_b"
    LAST_WRITER_WINS = "last_writer_wins"


class DeletePolicy(StrEnum):
    PROPAGATE = "propagate"
    IGNORE = "ignore"
    TOMBSTONE = "tombstone"


class State(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class Side:
    connection_id: uuid.UUID
    entity: str

    def __post_init__(self) -> None:
        if not _ENTITY.fullmatch(self.entity):
            raise ValidationFailedError("entity must be a lowercase identifier, e.g. 'issue'")


@dataclass(frozen=True, slots=True)
class SyncPair:
    id: uuid.UUID
    tenant_id: TenantId
    side_a: Side
    side_b: Side
    direction: Direction
    mapping: JSONObject
    conflict_policy: ConflictPolicy
    delete_policy: DeletePolicy
    state: State
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    def revise(
        self,
        now: dt.datetime,
        *,
        direction: Direction | None = None,
        mapping: JSONObject | None = None,
        conflict_policy: ConflictPolicy | None = None,
        delete_policy: DeletePolicy | None = None,
    ) -> SyncPair:
        new_direction = direction or self.direction
        new_mapping = mapping if mapping is not None else self.mapping
        # Changing the direction alone can invalidate a mapping, so it's always rechecked.
        parse_mapping(new_mapping, new_direction)
        return replace(
            self,
            direction=new_direction,
            mapping=new_mapping,
            conflict_policy=conflict_policy or self.conflict_policy,
            delete_policy=delete_policy or self.delete_policy,
            version=self.version + 1,
            updated_at=now,
        )

    def with_state(self, state: State, now: dt.datetime) -> SyncPair:
        if state is self.state:
            return self
        return replace(self, state=state, version=self.version + 1, updated_at=now)


def new_pair(
    tenant_id: TenantId,
    *,
    side_a: Side,
    side_b: Side,
    direction: Direction,
    mapping: JSONObject,
    conflict_policy: ConflictPolicy,
    delete_policy: DeletePolicy,
    now: dt.datetime,
) -> SyncPair:
    if side_a == side_b:
        raise ValidationFailedError("a pair can't sync an entity with itself")
    parse_mapping(mapping, direction)
    return SyncPair(
        id=uuid.uuid7(),
        tenant_id=tenant_id,
        side_a=side_a,
        side_b=side_b,
        direction=direction,
        mapping=mapping,
        conflict_policy=conflict_policy,
        delete_policy=delete_policy,
        state=State.ACTIVE,
        version=1,
        created_at=now,
        updated_at=now,
    )
