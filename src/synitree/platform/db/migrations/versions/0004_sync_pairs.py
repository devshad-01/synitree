"""Sync pairs.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- Target of the composite foreign keys below. FK checks bypass RLS, so a plain
        -- REFERENCES connections(id) would let one tenant point at another tenant's connection.
        ALTER TABLE connections ADD CONSTRAINT connections_tenant_id_id_key UNIQUE (tenant_id, id);

        CREATE TABLE sync_pairs (
            id              uuid        PRIMARY KEY,
            tenant_id       uuid        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            side_a          uuid        NOT NULL,
            entity_a        text        NOT NULL CHECK (entity_a ~ '^[a-z][a-z0-9_]{0,62}$'),
            side_b          uuid        NOT NULL,
            entity_b        text        NOT NULL CHECK (entity_b ~ '^[a-z][a-z0-9_]{0,62}$'),
            direction       text        NOT NULL CHECK (direction IN ('a_to_b', 'b_to_a', 'both')),
            mapping         jsonb       NOT NULL CHECK (jsonb_typeof(mapping) = 'object'),
            conflict_policy text        NOT NULL CHECK (conflict_policy IN
                                ('merge_then_manual', 'prefer_a', 'prefer_b', 'last_writer_wins')),
            delete_policy   text        NOT NULL CHECK (delete_policy IN
                                ('propagate', 'ignore', 'tombstone')),
            state           text        NOT NULL CHECK (state IN ('active', 'paused')),
            version         integer     NOT NULL CHECK (version > 0),
            created_at      timestamptz NOT NULL,
            updated_at      timestamptz NOT NULL,
            -- NO ACTION (checked at statement end), not RESTRICT, so deleting a tenant can
            -- cascade through both connections and pairs in one statement.
            FOREIGN KEY (tenant_id, side_a) REFERENCES connections (tenant_id, id),
            FOREIGN KEY (tenant_id, side_b) REFERENCES connections (tenant_id, id),
            CHECK (side_a <> side_b OR entity_a <> entity_b),
            UNIQUE (tenant_id, side_a, entity_a, side_b, entity_b)
        );
        CREATE INDEX sync_pairs_tenant_page ON sync_pairs (tenant_id, created_at, id);
        CREATE INDEX sync_pairs_side_b ON sync_pairs (tenant_id, side_b);

        ALTER TABLE sync_pairs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE sync_pairs FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON sync_pairs
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE sync_pairs;
        ALTER TABLE connections DROP CONSTRAINT connections_tenant_id_id_key;
    """)
