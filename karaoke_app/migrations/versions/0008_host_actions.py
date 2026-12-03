"""host_actions: the audit log of what hosts (and the API key) changed

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "host_actions",
        sa.Column("action_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("actor", sa.String(24), nullable=False),  # the host's name then, or "API key"
        sa.Column(  # kept when the host's account goes, so the log outlives it
            "actor_player_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("players.player_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.Text(), nullable=False),  # "grant host", "revoke host", or "<METHOD> <path>"
        sa.Column("target", sa.Text(), nullable=True),  # the player granted or revoked
    )
    op.create_index("ix_host_actions_at", "host_actions", ["at"])


def downgrade() -> None:
    op.drop_table("host_actions")
