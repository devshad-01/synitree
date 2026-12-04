"""A pytest suite every connector must pass. Subclass it and provide the `connector` fixture.

    class TestGitea(ConnectorConformance):
        entity = "issue"

        @pytest.fixture
        def connector(self, gitea_sandbox) -> Connector: ...

Needs `pytest` and `pytest-asyncio` (asyncio mode "auto"). Override `sample()` when the entity
needs fields other than a title.
"""

from typing import ClassVar

import pytest

from synitree_sdk import ChangeQuery, ConflictError, Connector, JSONValue, Record

PAGE = 2


class ConnectorConformance:
    entity: ClassVar[str]

    @pytest.fixture
    def connector(self) -> Connector:
        raise NotImplementedError("subclasses provide a connector fixture")

    def sample(self, n: int) -> dict[str, JSONValue]:
        return {"title": f"conformance record {n}"}

    async def _create(self, connector: Connector, n: int) -> str:
        result = await connector.upsert(
            self.entity,
            self.sample(n),
            record_id=None,
            expected_version=None,
            idempotency_key=f"conformance-create-{n}",
            sync_key=f"conformance-sync-{n}",
        )
        return result.id

    async def test_capabilities_name_the_entity(self, connector: Connector) -> None:
        assert self.entity in connector.capabilities().entities
        assert connector.schema(self.entity).name == self.entity

    async def test_create_get_update_delete(self, connector: Connector) -> None:
        record_id = await self._create(connector, 1)
        created = await connector.get(self.entity, record_id)
        assert created is not None
        assert created.updated_at.tzinfo is not None

        updated = await connector.upsert(
            self.entity,
            self.sample(2),
            record_id=record_id,
            expected_version=created.version,
            idempotency_key="conformance-update",
            sync_key="conformance-sync-1",
        )
        assert updated.id == record_id
        assert updated.version != created.version

        if connector.capabilities().can_delete:
            await connector.delete(self.entity, record_id, idempotency_key="conformance-delete")
            after = await connector.get(self.entity, record_id)
            assert after is None or after.deleted

    async def test_retried_create_is_not_duplicated(self, connector: Connector) -> None:
        first = await self._create(connector, 3)
        if connector.capabilities().supports_idempotency_key:
            assert await self._create(connector, 3) == first
        found = await connector.find_by_sync_key(self.entity, "conformance-sync-3")
        assert found is not None
        assert found.id == first

    async def test_stale_expected_version_conflicts(self, connector: Connector) -> None:
        record_id = await self._create(connector, 4)
        current = await connector.get(self.entity, record_id)
        assert current is not None
        await connector.upsert(
            self.entity,
            self.sample(5),
            record_id=record_id,
            expected_version=current.version,
            idempotency_key="conformance-bump",
            sync_key="conformance-sync-4",
        )
        with pytest.raises(ConflictError):
            await connector.upsert(
                self.entity,
                self.sample(6),
                record_id=record_id,
                expected_version=current.version,
                idempotency_key="conformance-stale",
                sync_key="conformance-sync-4",
            )

    async def test_changes_are_ordered_and_resumable(self, connector: Connector) -> None:
        created = {await self._create(connector, n) for n in range(10, 15)}
        seen: list[Record] = []
        query = ChangeQuery(since=None, after_id=None, limit=PAGE)
        while True:
            page = await connector.changes(self.entity, query)
            assert len(page) <= PAGE
            seen.extend(page)
            if len(page) < PAGE:
                break
            last = page[-1]
            query = ChangeQuery(since=last.updated_at, after_id=last.id, limit=PAGE)

        keys = [(r.updated_at, r.id) for r in seen]
        assert keys == sorted(keys), "changes must come oldest first by (updated_at, id)"
        assert len(keys) == len(set(keys)), "paging must not repeat a record"
        assert created <= {r.id for r in seen}, "paging must not skip a record"

    async def test_missing_record_reads_as_none(self, connector: Connector) -> None:
        assert await connector.get(self.entity, "conformance-does-not-exist") is None
