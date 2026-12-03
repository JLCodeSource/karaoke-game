"""queue_entries: the player who joined a turn while signed in, and when its result was saved

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "queue_entries",
        sa.Column(
            "player_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("players.player_id", ondelete="SET NULL", name="fk_queue_entries_player"),
            nullable=True,
        ),
    )
    op.add_column("queue_entries", sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("queue_entries", "scored_at")
    op.drop_constraint("fk_queue_entries_player", "queue_entries", type_="foreignkey")
    op.drop_column("queue_entries", "player_id")
