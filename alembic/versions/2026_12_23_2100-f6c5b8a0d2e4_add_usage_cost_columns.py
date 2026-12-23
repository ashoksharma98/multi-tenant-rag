"""add_usage_cost_columns

Revision ID: f6c5b8a0d2e4
Revises: e5b4a7f9c1d3
Create Date: 2026-12-23 21:00:00

NULL for older rows: which model answered was not recorded then.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f6c5b8a0d2e4"
down_revision: str | Sequence[str] | None = "e5b4a7f9c1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("usage_logs", sa.Column("llm_model", sa.String(length=100), nullable=True))
    op.add_column("usage_logs", sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True))
    op.add_column("usage_logs", sa.Column("request_id", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("usage_logs", "request_id")
    op.drop_column("usage_logs", "cost_usd")
    op.drop_column("usage_logs", "llm_model")
