"""add personal colour palette and per-item palette verdicts

Revision ID: b8e4d1f6a3c7
Revises: a7d3c9e1f5b2
Create Date: 2026-12-17

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "b8e4d1f6a3c7"
down_revision: str | None = "a7d3c9e1f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_clothing_items_user_palette_verdict"


def upgrade() -> None:
    op.add_column("user_preferences", sa.Column("color_palette", JSONB(), nullable=True))
    op.add_column("clothing_items", sa.Column("palette_fit", sa.SmallInteger(), nullable=True))
    op.add_column("clothing_items", sa.Column("palette_verdict", sa.String(10), nullable=True))
    op.add_column("clothing_items", sa.Column("palette_match", JSONB(), nullable=True))
    op.create_index(INDEX, "clothing_items", ["user_id", "palette_verdict"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name="clothing_items")
    op.drop_column("clothing_items", "palette_match")
    op.drop_column("clothing_items", "palette_verdict")
    op.drop_column("clothing_items", "palette_fit")
    op.drop_column("user_preferences", "color_palette")
