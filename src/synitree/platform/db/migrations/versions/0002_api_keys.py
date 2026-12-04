"""API keys.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE api_keys (
            id           uuid        PRIMARY KEY,
            tenant_id    uuid        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            name         text        NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
            prefix       text        NOT NULL UNIQUE CHECK (prefix ~ '^[0-9a-f]{12}$'),
            secret_hash  bytea       NOT NULL CHECK (octet_length(secret_hash) = 32),
            created_at   timestamptz NOT NULL,
            last_used_at timestamptz,
            revoked_at   timestamptz
        );
        CREATE INDEX api_keys_tenant_page ON api_keys (tenant_id, created_at, id);

        ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;
        ALTER TABLE api_keys FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON api_keys
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

        -- Authentication runs before the tenant is known, so the lookup by prefix is cross-tenant.
        GRANT SELECT, UPDATE (last_used_at) ON api_keys TO synitree_system;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE api_keys;")
