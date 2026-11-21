"""performances: a player's score for a song

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "performances",
        sa.Column("performance_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "player_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "song_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("songs.song_id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_performances_song_score", "performances", ["song_id", "score"])
    op.create_index("ix_performances_player_created", "performances", ["player_id", "created_at"])


def downgrade() -> None:
    op.drop_table("performances")
