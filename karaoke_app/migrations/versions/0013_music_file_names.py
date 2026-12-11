"""music_files: a name the host chose, whether the tags hold a placeholder, and the name before a rename

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A copy of placeholder_names.py's patterns as they were when this migration was written: it fills the flag for the
# files indexed so far (later scans compute it with the code).
_TRACK = r"(?:audio\s*)?track\s*0*\d+"
_TITLE = rf"(?:{_TRACK}|\d+\s*[-._]\s*{_TRACK}|unknown|untitled|no title|unknown title)"
_ARTIST = r"(?:[<\[(]?\s*unknown(?:\s+artist)?\s*[>\])]?|no artist)"


def upgrade() -> None:
    op.add_column("music_files", sa.Column("name_unknown", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("music_files", sa.Column("chosen_title", sa.Text(), nullable=True))
    op.add_column("music_files", sa.Column("chosen_artist", sa.Text(), nullable=True))
    op.add_column("music_files", sa.Column("renamed_from", sa.Text(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE music_files SET name_unknown = ("
            "btrim(title) = '' OR title ~* :title_pattern"
            " OR artist IS NULL OR btrim(artist) = '' OR artist ~* :artist_pattern)"
        ).bindparams(title_pattern=rf"^\s*{_TITLE}\s*$", artist_pattern=rf"^\s*{_ARTIST}\s*$")
    )


def downgrade() -> None:
    op.drop_column("music_files", "renamed_from")
    op.drop_column("music_files", "chosen_artist")
    op.drop_column("music_files", "chosen_title")
    op.drop_column("music_files", "name_unknown")
