"""music_folders and music_files: the folders the host added and an index of the songs found in them

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-06
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "music_folders",
        sa.Column("folder_id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("path", sa.Text(), nullable=False, unique=True),  # relative to the mounted music root; "." is the root
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("added_by", sa.String(80), nullable=False),  # a host's name, "API key" or "setup"
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_scan_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scan_status", sa.String(16), nullable=False, server_default="never"),  # never, scanning, done, failed
    )
    op.create_table(
        "music_files",
        sa.Column("file_id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("folder_id", sa.Integer(), sa.ForeignKey("music_folders.folder_id", ondelete="CASCADE"), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),  # relative to the folder, forward slashes
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("artist", sa.Text(), nullable=True),
        sa.Column("album", sa.Text(), nullable=True),
        sa.Column("duration", sa.Float(), nullable=True),
        sa.Column("lyrics_found", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("lyrics_kind", sa.String(8), nullable=True),  # synced or plain
        sa.Column("lyrics_source", sa.String(16), nullable=True),  # "lrc file" or "embedded"
        sa.Column("art_from", sa.String(16), nullable=True),  # "embedded" or "folder"
        sa.Column("pitch_found", sa.Boolean(), nullable=True),  # None: not looked for yet
        sa.Column(  # a deleted song makes its file importable again
            "song_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("songs.song_id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("folder_id", "path", name="uq_music_files_folder_path"),
    )
    # Today's single folder carries over as the first one: the app sees it at MUSIC_ROOT. A chosen host root is not
    # registered whole (compose sets MUSIC_AUTO_ADD=0): the host picks folders in it.
    if os.getenv("MUSIC_ROOT") and os.getenv("MUSIC_AUTO_ADD") != "0":
        op.execute("INSERT INTO music_folders (path, label, added_by) VALUES ('.', 'Music', 'setup')")


def downgrade() -> None:
    op.drop_table("music_files")
    op.drop_table("music_folders")
