"""music_files: what timing data a file has (word timing, pitch) and when LRCLIB was last asked

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("music_files", sa.Column("has_word_timing", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("music_files", sa.Column("has_pitch", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("music_files", sa.Column("lrclib_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE music_files SET has_pitch = COALESCE(pitch_found, false)")
    op.drop_column("music_files", "pitch_found")


def downgrade() -> None:
    op.add_column("music_files", sa.Column("pitch_found", sa.Boolean(), nullable=True))
    op.execute("UPDATE music_files SET pitch_found = has_pitch")
    op.drop_column("music_files", "lrclib_checked_at")
    op.drop_column("music_files", "has_pitch")
    op.drop_column("music_files", "has_word_timing")
