"""enable_row_level_security

Revision ID: a1f0c3d5e7b9
Revises: 7f422af48e85
Create Date: 2026-12-23 12:00:00

Tenant isolation enforced by Postgres itself. The app connects as
`ai_engine_app` (no superuser, no BYPASSRLS, owns nothing) and names the tenant
per transaction in `app.tenant_id`; see app/db/tenant_context.py.

NOTE for later data migrations: FORCE applies the policies to the table owner
too, so unless the migration role is a superuser or has BYPASSRLS, an UPDATE
here would silently match zero rows.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1f0c3d5e7b9"
down_revision: str | Sequence[str] | None = "7f422af48e85"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "ai_engine_app"

# NULLIF: once a transaction-local setting has been used on a connection, it
# reads back as '' (not NULL) afterwards, and ''::uuid would raise an error.
TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

TENANT_COLUMN = {
    "tenants": "id",
    "users": "tenant_id",
    "refresh_tokens": "tenant_id",
    "tenant_invites": "tenant_id",
    "documents": "tenant_id",
    "document_chunks": "tenant_id",
    "chat_sessions": "tenant_id",
    "chat_messages": "tenant_id",
    "credit_transactions": "tenant_id",
    "usage_logs": "tenant_id",
}

# Login, refresh and invite acceptance run before the tenant is known. These
# read-only policies expose just the rows whose email / token hash the caller
# already holds.
IDENTITY_LOOKUP = {
    "users": "email = ANY (string_to_array(current_setting('app.lookup_emails', true), E'\\n'))",
    "refresh_tokens": "token_hash = current_setting('app.lookup_token_hash', true)",
    "tenant_invites": "token_hash = current_setting('app.lookup_token_hash', true)",
}

# The ledger and usage log are append-only for the app.
GRANTS = {
    "plans": "SELECT",
    "tenants": "SELECT, INSERT, UPDATE",
    "credit_transactions": "SELECT, INSERT",
    "usage_logs": "SELECT, INSERT",
}


def upgrade() -> None:
    # refresh_tokens was only reachable through users; give it its own tenant.
    op.add_column("refresh_tokens", sa.Column("tenant_id", sa.UUID(), nullable=True))
    op.execute(
        "UPDATE refresh_tokens t SET tenant_id = u.tenant_id FROM users u WHERE u.id = t.user_id"
    )
    op.alter_column("refresh_tokens", "tenant_id", nullable=False)
    op.create_index("ix_refresh_tokens_tenant_id", "refresh_tokens", ["tenant_id"])
    op.create_foreign_key(
        "refresh_tokens_tenant_id_fkey",
        "refresh_tokens",
        "tenants",
        ["tenant_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # NOLOGIN: an operator enables login with a password (see README), so no
    # credential ever lives in a migration. Roles are cluster-wide, hence the
    # tolerance for one that already exists.
    op.execute(
        f"""
        DO $$ BEGIN
            CREATE ROLE {APP_ROLE} NOLOGIN;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END $$
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    for table in ("plans", *TENANT_COLUMN):
        privileges = GRANTS.get(table, "SELECT, INSERT, UPDATE, DELETE")
        op.execute(f"GRANT {privileges} ON {table} TO {APP_ROLE}")

    for table, column in TENANT_COLUMN.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({column} = {TENANT}) WITH CHECK ({column} = {TENANT})"
        )
    for table, condition in IDENTITY_LOOKUP.items():
        op.execute(f"CREATE POLICY identity_lookup ON {table} FOR SELECT USING ({condition})")


def downgrade() -> None:
    for table in IDENTITY_LOOKUP:
        op.execute(f"DROP POLICY identity_lookup ON {table}")
    for table in TENANT_COLUMN:
        op.execute(f"DROP POLICY tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    for table in ("plans", *TENANT_COLUMN):
        op.execute(f"REVOKE ALL ON {table} FROM {APP_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
    # The role itself is left: other databases in the cluster may use it.
    op.drop_constraint("refresh_tokens_tenant_id_fkey", "refresh_tokens", type_="foreignkey")
    op.drop_index("ix_refresh_tokens_tenant_id", table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "tenant_id")
