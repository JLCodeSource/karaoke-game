"""administrators: a role above hosts, and approval of new accounts

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("players", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    # accounts that predate approval count as approved
    op.add_column("players", sa.Column("approved", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("players", "approved")
    op.drop_column("players", "is_admin")
