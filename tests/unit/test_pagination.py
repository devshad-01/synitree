import datetime as dt
import uuid
from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st

from synitree.shared.errors import ValidationFailedError
from synitree.shared.pagination import MAX_LIMIT, PageRequest, Position, page_of


@dataclass(frozen=True)
class Row:
    id: uuid.UUID
    created_at: dt.datetime


@given(
    created_at=st.datetimes(timezones=st.just(dt.UTC)),
    id_=st.uuids(),
)
def test_cursor_round_trips(created_at: dt.datetime, id_: uuid.UUID) -> None:
    position = Position(created_at, id_)
    assert Position.decode(position.encode()) == position


@pytest.mark.parametrize("cursor", ["", "not base64!", "W10", "WyJub3QtYS1kYXRlIiwgIngiXQ"])
def test_garbage_cursors_are_validation_errors(cursor: str) -> None:
    with pytest.raises(ValidationFailedError):
        Position.decode(cursor)


@pytest.mark.parametrize("limit", [0, MAX_LIMIT + 1])
def test_limit_bounds(limit: int) -> None:
    with pytest.raises(ValidationFailedError):
        PageRequest(limit=limit)


def test_page_of_uses_the_extra_row_only_as_a_signal() -> None:
    now = dt.datetime.now(dt.UTC)
    rows = [Row(uuid.uuid4(), now + dt.timedelta(seconds=i)) for i in range(3)]
    page = page_of(rows, PageRequest(limit=2))
    assert page.items == rows[:2]
    assert page.next == Position(rows[1].created_at, rows[1].id)
    assert page_of(rows[:2], PageRequest(limit=2)).next is None
