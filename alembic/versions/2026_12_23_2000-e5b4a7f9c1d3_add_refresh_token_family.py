"""add_refresh_token_family

Revision ID: e5b4a7f9c1d3
Revises: d4a3f6e8b0c2
Create Date: 2026-12-23 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e5b4a7f9c1d3"
down_revision: str | Sequence[str] | None = "d4a3f6e8b0c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The default gives every existing token a family of its own. An UPDATE
    # could silently match nothing here, because of row-level security.
    op.add_column(
        "refresh_tokens",
        sa.Column(
            "family_id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
    )
    op.alter_column("refresh_tokens", "family_id", server_default=None)
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])


def downgrade() -> None:
    op.drop_index("ix_refresh_tokens_family_id", table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "family_id")
