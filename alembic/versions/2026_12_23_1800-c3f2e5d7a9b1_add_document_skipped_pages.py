"""add_document_skipped_pages

Revision ID: c3f2e5d7a9b1
Revises: b2e1d4c6f8a0
Create Date: 2026-12-23 18:00:00

Empty for documents ingested before this, which means "not recorded" for them.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c3f2e5d7a9b1"
down_revision: str | Sequence[str] | None = "b2e1d4c6f8a0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("skipped_pages", sa.ARRAY(sa.Integer()), server_default="{}", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("documents", "skipped_pages")
