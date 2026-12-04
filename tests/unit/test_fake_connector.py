import datetime as dt
from collections.abc import Iterator

import pytest

from synitree.connectors.fake import SYSTEMS, FakeConnector, FakeSystem, Fault, FaultKind
from synitree_sdk import (
    AuthError,
    ChangeQuery,
    ConnectorContext,
    NotFoundError,
    PermanentError,
    RateLimitedError,
    Record,
    RetryableError,
)

T0 = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


@pytest.fixture
def system() -> Iterator[FakeSystem]:
    system = FakeSystem()
    SYSTEMS["unit"] = system
    yield system
    SYSTEMS.pop("unit", None)


def connector(*, idempotency: bool = True) -> FakeConnector:
    return FakeConnector(
        ConnectorContext("fake://unit", {"system": "unit", "idempotency": idempotency}, {})
    )


async def create(c: FakeConnector, key: str, title: str = "t") -> str:
    result = await c.upsert(
        "item",
        {"title": title},
        record_id=None,
        expected_version=None,
        idempotency_key=key,
        sync_key=f"sync-{key}",
    )
    return result.id


async def test_a_lost_response_is_absorbed_by_the_idempotency_key(system: FakeSystem) -> None:
    system.inject(Fault("upsert", FaultKind.FAIL_AFTER))
    c = connector()
    with pytest.raises(RetryableError):
        await create(c, "k1")
    assert len(system.records("item")) == 1, "the write was applied before the error"
    await create(c, "k1")
    assert len(system.records("item")) == 1, "the retry didn't apply it twice"


async def test_without_idempotency_keys_the_retry_duplicates(system: FakeSystem) -> None:
    """What the core must prevent with find_by_sync_key for systems like this."""
    system.inject(Fault("upsert", FaultKind.FAIL_AFTER))
    c = connector(idempotency=False)
    with pytest.raises(RetryableError):
        await create(c, "k1")
    assert await c.find_by_sync_key("item", "sync-k1") is not None


async def test_fail_before_changes_nothing(system: FakeSystem) -> None:
    system.inject(Fault("upsert", FaultKind.FAIL_BEFORE))
    with pytest.raises(RetryableError):
        await create(connector(), "k1")
    assert system.records("item") == []


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        (FaultKind.RATE_LIMIT, RateLimitedError),
        (FaultKind.PERMANENT, PermanentError),
        (FaultKind.AUTH, AuthError),
    ],
)
async def test_faults_raise_the_documented_classes(
    system: FakeSystem, kind: FaultKind, error: type[Exception]
) -> None:
    system.inject(Fault("*", kind, times=1))
    with pytest.raises(error):
        await connector().get("item", "x")
    assert await connector().get("item", "x") is None, "the fault was used up"


async def test_rate_limit_carries_retry_after(system: FakeSystem) -> None:
    system.inject(Fault("changes", FaultKind.RATE_LIMIT))
    with pytest.raises(RateLimitedError) as exc:
        await connector().changes("item", ChangeQuery(None, None, 10))
    assert exc.value.retry_after == 1.0


async def test_deletes_are_tombstones_visible_in_changes(system: FakeSystem) -> None:
    c = connector()
    record_id = await create(c, "k1")
    await c.delete("item", record_id, idempotency_key="d1")
    [record] = await c.changes("item", ChangeQuery(None, None, 10))
    assert record.deleted
    with pytest.raises(NotFoundError):
        await c.delete("item", "missing", idempotency_key="d2")


async def test_seeded_records_have_no_sync_key(system: FakeSystem) -> None:
    seeded = system.seed("item", {"title": "made by a human"})
    c = connector()
    assert (await c.get("item", seeded.id)) == seeded


def test_unknown_system_is_a_permanent_error() -> None:
    with pytest.raises(PermanentError, match="no fake system"):
        FakeConnector(ConnectorContext("fake://x", {"system": "nope"}, {}))


@pytest.mark.parametrize(
    ("since", "after_id", "admitted"),
    [
        (None, None, ["a", "b", "c"]),
        (T0, None, ["a", "b", "c"]),
        (T0, "a", ["b", "c"]),
        (T0 + dt.timedelta(seconds=1), None, ["c"]),
    ],
)
def test_change_query_reference_semantics(
    since: dt.datetime | None, after_id: str | None, admitted: list[str]
) -> None:
    records = [
        Record("a", "1", T0),
        Record("b", "1", T0),
        Record("c", "1", T0 + dt.timedelta(seconds=1)),
    ]
    query = ChangeQuery(since, after_id, 10)
    assert [r.id for r in records if query.admits(r)] == admitted


def test_records_need_timezone_aware_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        Record("a", "1", dt.datetime(2026, 1, 1))  # noqa: DTZ001 - the point of the test
