"""ratings: one row per listening judgement of a separated stem

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ratings",
        sa.Column("rating_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("song_id", postgresql.UUID(as_uuid=True), nullable=False),  # no foreign key: ratings outlive the song
        sa.Column("artist", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("excerpt_start", sa.Float(), nullable=False),
        sa.Column("excerpt_duration", sa.Float(), nullable=False),
        sa.Column("option", sa.String(64), nullable=False),
        sa.Column("stem", sa.String(16), nullable=False),
        sa.Column("score", sa.SmallInteger(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("score BETWEEN 1 AND 5", name="ck_ratings_score"),
        sa.CheckConstraint("stem IN ('vocals', 'backing')", name="ck_ratings_stem"),
        sa.CheckConstraint("excerpt_start >= 0", name="ck_ratings_excerpt_start"),
        sa.CheckConstraint("excerpt_duration > 0", name="ck_ratings_excerpt_duration"),
    )
    op.create_index("ix_ratings_song", "ratings", ["song_id"])
    op.create_index("ix_ratings_option_stem", "ratings", ["option", "stem"])
    op.create_index("ix_ratings_created", "ratings", ["created_at"])


def downgrade() -> None:
    op.drop_table("ratings")
