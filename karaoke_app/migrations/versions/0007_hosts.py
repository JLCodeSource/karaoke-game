"""hosts: players who may run the night and manage songs without the shared API key

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("players", sa.Column("is_host", sa.Boolean(), nullable=False, server_default=sa.false()))
    # a sign-in with the authenticator code or a passkey; only such a session carries a host's powers
    op.add_column("player_sessions", sa.Column("second_factor", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("player_sessions", "second_factor")
    op.drop_column("players", "is_host")
