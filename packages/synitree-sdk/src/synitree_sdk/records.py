"""Value types that cross the connector boundary, frozen so connectors can't mutate core state."""

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

type JSONValue = str | int | float | bool | list[JSONValue] | dict[str, JSONValue] | None


@dataclass(frozen=True, slots=True)
class Record:
    """One record as the external system reports it."""

    id: str
    version: str
    updated_at: dt.datetime
    fields: Mapping[str, JSONValue] = field(default_factory=dict)
    deleted: bool = False

    def __post_init__(self) -> None:
        if self.updated_at.tzinfo is None:
            raise ValueError("Record.updated_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class WriteResult:
    id: str
    version: str


@dataclass(frozen=True, slots=True)
class ChangeQuery:
    """Which changes to return, oldest first by `(updated_at, id)`, ids compared as plain strings.

    With `after_id` set, return records strictly after `(since, after_id)`. Without it, return
    records with `updated_at >= since` (or all records when `since` is None).
    """

    since: dt.datetime | None
    after_id: str | None
    limit: int

    def admits(self, record: Record) -> bool:
        """The reference semantics, so fakes and tests agree with real connectors."""
        if self.since is None:
            return True
        if self.after_id is None:
            return record.updated_at >= self.since
        return (record.updated_at, record.id) > (self.since, self.after_id)


class FieldType(StrEnum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    DATE = "date"
    DATETIME = "datetime"
    LIST = "list"
    OBJECT = "object"


@dataclass(frozen=True, slots=True)
class FieldSpec:
    type: FieldType
    required: bool = False
    read_only: bool = False


@dataclass(frozen=True, slots=True)
class EntitySchema:
    name: str
    fields: Mapping[str, FieldSpec]
