"""The fake connector passes the same conformance suite real connectors must pass."""

import datetime as dt
from collections.abc import Iterator
from typing import override

import pytest

from synitree.connectors.fake import SYSTEMS, FakeConnector, FakeSystem
from synitree_sdk import Connector, ConnectorContext
from synitree_sdk.testing.conformance import ConnectorConformance

FROZEN = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def _connector(system: FakeSystem, *, idempotency: bool) -> Iterator[Connector]:
    SYSTEMS["conformance"] = system
    try:
        yield FakeConnector(
            ConnectorContext(
                base_url="fake://conformance",
                config={"system": "conformance", "idempotency": idempotency},
                credentials={},
            )
        )
    finally:
        SYSTEMS.pop("conformance", None)


class TestFakeWithIdempotencyKeys(ConnectorConformance):
    entity = "item"

    @pytest.fixture
    @override
    def connector(self) -> Iterator[Connector]:
        yield from _connector(FakeSystem(), idempotency=True)


class TestFakeWithSyncKeysOnly(ConnectorConformance):
    entity = "item"

    @pytest.fixture
    @override
    def connector(self) -> Iterator[Connector]:
        yield from _connector(FakeSystem(), idempotency=False)


class TestFakeWithEqualTimestamps(ConnectorConformance):
    """Every record shares one timestamp, so paging rests entirely on the id tie-break."""

    entity = "item"

    @pytest.fixture
    @override
    def connector(self) -> Iterator[Connector]:
        yield from _connector(FakeSystem(now=lambda: FROZEN), idempotency=True)
