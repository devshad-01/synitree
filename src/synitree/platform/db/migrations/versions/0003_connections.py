"""Connections to external systems, with envelope-encrypted credentials.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE connections (
            id                 uuid        PRIMARY KEY,
            tenant_id          uuid        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            name               text        NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
            connector          text        NOT NULL CHECK (connector ~ '^[a-z][a-z0-9_-]{1,39}$'),
            base_url           text        NOT NULL CHECK (char_length(base_url) <= 2048),
            config             jsonb       NOT NULL CHECK (jsonb_typeof(config) = 'object'),
            credentials        bytea       NOT NULL,
            credentials_key_id text        NOT NULL,
            version            integer     NOT NULL CHECK (version > 0),
            created_at         timestamptz NOT NULL,
            updated_at         timestamptz NOT NULL,
            UNIQUE (tenant_id, name)
        );
        CREATE INDEX connections_tenant_page ON connections (tenant_id, created_at, id);

        ALTER TABLE connections ENABLE ROW LEVEL SECURITY;
        ALTER TABLE connections FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON connections
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE connections;")
