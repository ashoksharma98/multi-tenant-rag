"""add_chunk_page_and_section

Revision ID: b2e1d4c6f8a0
Revises: a1f0c3d5e7b9
Create Date: 2026-12-23 17:00:00

NULL for chunks ingested before this: their pages were merged on extraction and
the original files were not kept, so there is nothing to backfill from.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b2e1d4c6f8a0"
down_revision: str | Sequence[str] | None = "a1f0c3d5e7b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("document_chunks", sa.Column("page_number", sa.Integer(), nullable=True))
    op.add_column("document_chunks", sa.Column("section", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("document_chunks", "section")
    op.drop_column("document_chunks", "page_number")
