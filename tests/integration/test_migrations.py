import psycopg

from synitree.platform.db import migrator
from tests.conftest import Dsns


def _tables(dsn: str) -> set[str]:
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    return {row[0] for row in rows}


def test_round_trip(migrated: Dsns) -> None:
    assert migrator.current(migrated.owner) == migrator.head()
    assert "tenants" in _tables(migrated.owner)

    migrator.downgrade(migrated.owner, "base")
    assert migrator.current(migrated.owner) is None
    assert "tenants" not in _tables(migrated.owner)

    migrator.upgrade(migrated.owner)
    assert migrator.current(migrated.owner) == migrator.head()


def test_tenants_table_forces_row_level_security(migrated: Dsns) -> None:
    with psycopg.connect(migrated.owner) as conn:
        row = conn.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'tenants'"
        ).fetchone()
    assert row == (True, True)
