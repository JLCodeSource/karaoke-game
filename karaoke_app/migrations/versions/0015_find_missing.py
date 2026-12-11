"""the "find what's missing" job: its runs and lookups, and a cover a lookup found for a folder file

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("music_files", sa.Column("online_cover", sa.LargeBinary(), nullable=True))
    op.create_table(
        "find_missing_runs",
        sa.Column("run_id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="running"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_find_missing_running", "find_missing_runs", ["state"], unique=True, postgresql_where=sa.text("state = 'running'")
    )
    op.create_table(
        "find_missing_items",
        sa.Column("item_id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("find_missing_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("target", sa.String(8), nullable=False),
        sa.Column("target_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_find_missing_items_run", "find_missing_items", ["run_id", "state", "item_id"])


def downgrade() -> None:
    op.drop_table("find_missing_items")
    op.drop_table("find_missing_runs")
    op.drop_column("music_files", "online_cover")
