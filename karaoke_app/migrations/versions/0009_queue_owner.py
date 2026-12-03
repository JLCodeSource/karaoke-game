"""queue owner: who added each turn, so guests manage only their own and hosts manage any

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # a player or a browser, as the routes name it; turns queued before this have none (hosts only)
    op.add_column("queue_entries", sa.Column("added_by", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("queue_entries", "added_by")
