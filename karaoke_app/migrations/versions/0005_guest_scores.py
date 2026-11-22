"""performances: guests' scores wait for a claim

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("performances", "player_id", nullable=True)
    op.add_column("performances", sa.Column("guest_name", sa.String(24), nullable=True))
    op.add_column("performances", sa.Column("claim_hash", sa.String(64), nullable=True))
    op.create_index("ix_performances_claim_hash", "performances", ["claim_hash"])


def downgrade() -> None:
    op.drop_index("ix_performances_claim_hash", table_name="performances")
    op.execute("DELETE FROM performances WHERE player_id IS NULL")
    op.drop_column("performances", "claim_hash")
    op.drop_column("performances", "guest_name")
    op.alter_column("performances", "player_id", nullable=False)
