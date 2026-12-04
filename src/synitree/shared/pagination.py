"""Keyset pagination with opaque cursors.

Cursors encode the last row's `(created_at, id)`. They aren't signed: a forged cursor can only skip
rows the caller's tenant can already see, because RLS scopes every query that uses one.
"""

import base64
import binascii
import datetime as dt
import json
import uuid
from dataclasses import dataclass
from typing import Protocol

from synitree.shared.errors import ValidationFailedError

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


@dataclass(frozen=True, slots=True)
class Position:
    created_at: dt.datetime
    id: uuid.UUID

    def encode(self) -> str:
        raw = json.dumps([self.created_at.isoformat(), str(self.id)]).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, cursor: str) -> Position:
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            created_at, id_ = json.loads(raw)
            return cls(dt.datetime.fromisoformat(created_at), uuid.UUID(id_))
        except (binascii.Error, ValueError, TypeError) as exc:
            raise ValidationFailedError("invalid pagination cursor") from exc


@dataclass(frozen=True, slots=True)
class PageRequest:
    limit: int = DEFAULT_LIMIT
    after: Position | None = None

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_LIMIT:
            raise ValidationFailedError(f"limit must be between 1 and {MAX_LIMIT}")


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next: Position | None


class Positioned(Protocol):
    @property
    def created_at(self) -> dt.datetime: ...

    @property
    def id(self) -> uuid.UUID: ...


def page_of[T: Positioned](rows: list[T], request: PageRequest) -> Page[T]:
    """Repositories fetch `limit + 1` rows; the extra row only signals that another page exists."""
    if len(rows) <= request.limit:
        return Page(rows, None)
    items = rows[: request.limit]
    return Page(items, Position(items[-1].created_at, items[-1].id))
