"""songs catalog

Revision ID: 0001
Revises:
Create Date: 2026-11-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "songs",
        sa.Column("song_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("source_ref", sa.Text(), nullable=True, unique=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("doc", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_songs_status", "songs", ["status"])
    # One index for "documents containing these fields" queries, and trigram indexes for substring search.
    op.execute("CREATE INDEX ix_songs_doc ON songs USING gin (doc jsonb_path_ops)")
    op.execute("CREATE INDEX ix_songs_title_trgm ON songs USING gin (lower(doc->>'title') gin_trgm_ops)")
    op.execute("CREATE INDEX ix_songs_artist_trgm ON songs USING gin (lower(doc->>'artist') gin_trgm_ops)")


def downgrade() -> None:
    op.drop_table("songs")
