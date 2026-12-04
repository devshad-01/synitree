"""HTTP representations of sync pairs."""

import datetime as dt
import uuid

from pydantic import BaseModel, Field, JsonValue

from synitree.controlplane.sync_pairs.domain import (
    ConflictPolicy,
    DeletePolicy,
    Side,
    State,
    SyncPair,
)
from synitree.controlplane.sync_pairs.service import NewSyncPair, SyncPairChanges
from synitree.shared.mapping import Direction

_ENTITY = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$", examples=["issue"])
_MAPPING_DOC = "How records map between the sides. See docs/08-mapping-spec.md."


class SideIn(BaseModel):
    connection_id: uuid.UUID
    entity: str = _ENTITY

    def to_side(self) -> Side:
        return Side(self.connection_id, self.entity)


class SideOut(BaseModel):
    connection_id: uuid.UUID
    entity: str

    @classmethod
    def of(cls, side: Side) -> SideOut:
        return cls(connection_id=side.connection_id, entity=side.entity)


class CreateSyncPair(BaseModel):
    side_a: SideIn
    side_b: SideIn
    direction: Direction
    mapping: dict[str, JsonValue] = Field(description=_MAPPING_DOC)
    conflict_policy: ConflictPolicy = ConflictPolicy.MERGE_THEN_MANUAL
    delete_policy: DeletePolicy = DeletePolicy.TOMBSTONE

    def to_new(self) -> NewSyncPair:
        return NewSyncPair(
            side_a=self.side_a.to_side(),
            side_b=self.side_b.to_side(),
            direction=self.direction,
            mapping=self.mapping,
            conflict_policy=self.conflict_policy,
            delete_policy=self.delete_policy,
        )


class UpdateSyncPair(BaseModel):
    """Fields left out stay as they are. The two sides can't be changed."""

    direction: Direction | None = None
    mapping: dict[str, JsonValue] | None = Field(default=None, description=_MAPPING_DOC)
    conflict_policy: ConflictPolicy | None = None
    delete_policy: DeletePolicy | None = None

    def to_changes(self) -> SyncPairChanges:
        return SyncPairChanges(
            direction=self.direction,
            mapping=self.mapping,
            conflict_policy=self.conflict_policy,
            delete_policy=self.delete_policy,
        )


class SyncPairOut(BaseModel):
    id: uuid.UUID
    side_a: SideOut
    side_b: SideOut
    direction: Direction
    mapping: dict[str, JsonValue]
    conflict_policy: ConflictPolicy
    delete_policy: DeletePolicy
    state: State
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    @classmethod
    def of(cls, p: SyncPair) -> SyncPairOut:
        return cls(
            id=p.id,
            side_a=SideOut.of(p.side_a),
            side_b=SideOut.of(p.side_b),
            direction=p.direction,
            mapping=p.mapping,
            conflict_policy=p.conflict_policy,
            delete_policy=p.delete_policy,
            state=p.state,
            version=p.version,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )


class SyncPairPage(BaseModel):
    items: list[SyncPairOut]
    next_cursor: str | None
