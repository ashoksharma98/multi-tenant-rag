"""make_ingestion_idempotent

Revision ID: d4a3f6e8b0c2
Revises: c3f2e5d7a9b1
Create Date: 2026-12-23 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4a3f6e8b0c2"
down_revision: str | Sequence[str] | None = "c3f2e5d7a9b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "uq_credit_transactions_tenant_idempotency_key"


def upgrade() -> None:
    op.add_column(
        "documents", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "credit_transactions", sa.Column("idempotency_key", sa.String(length=100), nullable=True)
    )
    op.create_unique_constraint(CONSTRAINT, "credit_transactions", ["tenant_id", "idempotency_key"])


def downgrade() -> None:
    op.drop_constraint(CONSTRAINT, "credit_transactions", type_="unique")
    op.drop_column("credit_transactions", "idempotency_key")
    op.drop_column("documents", "attempts")
