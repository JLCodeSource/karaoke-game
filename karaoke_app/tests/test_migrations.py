"""Every Alembic migration, upgraded and downgraded one step at a time on the real Postgres (a database of its own).

The schema is read back from the server after each step. A downgrade must restore exactly the schema the previous
revision left, so a new migration whose ``downgrade`` is missing, empty or incomplete fails here without any change to
this file.
"""

import asyncio
import shutil
import uuid
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import TypedDict

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from db import MIGRATIONS, alembic_config


class Schema(TypedDict):
    columns: list[tuple[str, ...]]
    indexes: list[tuple[str, ...]]
    constraints: list[tuple[str, ...]]


MIGRATION_TABLES = {
    "0001": {"songs"},
    "0002": {"songs", "queue_entries"},
    "0003": {"songs", "queue_entries", "players", "credentials", "player_sessions"},
    "0004": {"songs", "queue_entries", "players", "credentials", "player_sessions", "performances"},
}
MIGRATION_TABLES["0005"] = MIGRATION_TABLES["0004"]
MIGRATION_TABLES["0006"] = MIGRATION_TABLES["0005"] | {"ratings"}
MIGRATION_TABLES["0007"] = MIGRATION_TABLES["0006"]  # the host role is a column on players
MIGRATION_TABLES["0008"] = MIGRATION_TABLES["0007"] | {"host_actions"}
MIGRATION_TABLES["0009"] = MIGRATION_TABLES["0008"]  # who joined a turn, and when it was scored: columns on queue_entries
MIGRATION_TABLES["0010"] = MIGRATION_TABLES["0009"]  # who added a queue turn is a column on queue_entries
MIGRATION_TABLES["0011"] = MIGRATION_TABLES["0010"] | {"music_folders", "music_files"}
MIGRATION_TABLES["0012"] = MIGRATION_TABLES["0011"]  # music file timing: columns on music_files
MIGRATION_TABLES["0013"] = MIGRATION_TABLES["0012"]  # music file names: columns on music_files
MIGRATION_TABLES["0014"] = MIGRATION_TABLES["0013"]  # administrators: columns on players
MIGRATION_TABLES["0015"] = MIGRATION_TABLES["0014"] | {"find_missing_runs", "find_missing_items"}
MIGRATION_TABLES["0016"] = MIGRATION_TABLES["0015"] | {"app_settings"}


def _plain(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def _run(url: str, sql: str) -> None:
    async def go(conn: asyncpg.Connection) -> None:
        await conn.execute(sql)

    _connected(url, go)


def _connected[T](url: str, work: Callable[[asyncpg.Connection], Awaitable[T]]) -> T:
    """What ``work`` gives back, run on a connection to the database that is closed afterwards."""

    async def go() -> T:
        conn = await asyncpg.connect(_plain(url))
        try:
            return await work(conn)
        finally:
            await conn.close()

    return asyncio.run(go())


def read_schema(url: str) -> Schema:
    """Tables, columns, indexes and constraints of the public schema (the alembic_version bookkeeping left out)."""

    async def go() -> Schema:
        conn = await asyncpg.connect(_plain(url))
        try:
            columns = await conn.fetch(
                "SELECT table_name, column_name, data_type, character_maximum_length, is_nullable, column_default "
                "FROM information_schema.columns WHERE table_schema = 'public' AND table_name <> 'alembic_version' "
                "ORDER BY table_name, column_name"
            )
            indexes = await conn.fetch(
                "SELECT tablename, indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename <> 'alembic_version' ORDER BY indexname"
            )
            constraints = await conn.fetch(
                "SELECT conrelid::regclass::text AS tbl, conname, pg_get_constraintdef(oid) AS def FROM pg_constraint "
                "WHERE connamespace = 'public'::regnamespace AND conrelid::regclass::text <> 'alembic_version' "
                "ORDER BY conname"
            )
        finally:
            await conn.close()
        return Schema(
            columns=[tuple(r) for r in columns],
            indexes=[tuple(r) for r in indexes],
            constraints=[tuple(r) for r in constraints],
        )

    return asyncio.run(go())


def tables(schema: Schema) -> set[str]:
    return {row[0] for row in schema["columns"]}


def revisions(config: Config) -> list[str]:
    """Revision ids from the first to the head, failing on a branch (two heads)."""
    script = ScriptDirectory.from_config(config)
    assert len(script.get_heads()) == 1, "migrations must form one line"
    return [r.revision for r in reversed(list(script.walk_revisions()))]


def walk(url: str, config: Config) -> tuple[list[Schema], list[Schema]]:
    """Upgrade one revision at a time (schema after each), then downgrade one at a time (schema after each)."""
    ids = revisions(config)
    up: list[Schema] = [read_schema(url)]
    for rev in ids:
        command.upgrade(config, rev)
        up.append(read_schema(url))
    down: list[Schema] = []
    for _ in ids:
        command.downgrade(config, "-1")
        down.append(read_schema(url))
    return up, down


@pytest.fixture
def fresh_database(postgres_admin_url: str) -> Iterator[str]:
    name = f"migrations_test_{uuid.uuid4().hex[:12]}"
    _run(postgres_admin_url, f'CREATE DATABASE "{name}"')
    yield make_url(postgres_admin_url).set(database=name).render_as_string(hide_password=False)
    _run(postgres_admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_each_migration_adds_the_expected_tables(fresh_database: str) -> None:
    config = alembic_config(fresh_database)
    ids = revisions(config)
    assert ids == list(MIGRATION_TABLES)
    up, _ = walk(fresh_database, config)
    assert tables(up[0]) == set()
    for rev, schema in zip(ids, up[1:], strict=True):
        assert tables(schema) == MIGRATION_TABLES[rev], rev


def test_upgrade_to_head_makes_the_catalog_schema(fresh_database: str) -> None:
    command.upgrade(alembic_config(fresh_database), "head")
    schema = read_schema(fresh_database)
    columns = {(row[0], row[1]): row[4] for row in schema["columns"]}
    index_names = {row[1] for row in schema["indexes"]}
    assert columns[("performances", "player_id")] == "YES"  # 0005: a guest's score has no player yet
    assert ("performances", "guest_name") in columns
    assert ("performances", "claim_hash") in columns
    assert {"ix_songs_status", "ix_songs_doc", "ix_songs_title_trgm", "ix_performances_claim_hash"} <= index_names


def test_every_downgrade_restores_the_previous_schema(fresh_database: str) -> None:
    config = alembic_config(fresh_database)
    up, down = walk(fresh_database, config)
    # up[0] is the empty database, up[n] the schema after revision n; down[i] is the schema after undoing revision n-i.
    assert [*reversed(up[:-1])] == down
    assert tables(down[-1]) == set()


def test_a_second_upgrade_after_downgrading_to_base_works(fresh_database: str) -> None:
    config = alembic_config(fresh_database)
    command.upgrade(config, "head")
    head = read_schema(fresh_database)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    assert read_schema(fresh_database) == head


def test_every_migration_defines_a_downgrade() -> None:
    script = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused"))
    for rev in script.walk_revisions():
        assert callable(getattr(rev.module, "downgrade", None)), f"migration {rev.revision} has no downgrade()"


def _scripts_with(tmp_path: Path, body: str) -> Config:
    """A copy of the migrations plus a new one on top of the head whose downgrade is ``body``."""
    head = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused")).get_current_head()
    copy = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "versions" / "9999_new.py").write_text(
        f'revision = "9999"\ndown_revision = "{head}"\nbranch_labels = None\ndepends_on = None\n\n'
        "from alembic import op\n\n\n"
        'def upgrade() -> None:\n    op.execute("CREATE TABLE extras (id integer PRIMARY KEY)")\n\n\n'
        f"def downgrade() -> None:\n{body}\n"
    )
    config = alembic_config("postgresql+asyncpg://unused")
    config.set_main_option("script_location", str(copy))
    return config


def _with_url(config: Config, url: str) -> Config:
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def test_a_new_migration_with_a_complete_downgrade_passes(fresh_database: str, tmp_path: Path) -> None:
    config = _with_url(_scripts_with(tmp_path, '    op.execute("DROP TABLE extras")'), fresh_database)
    up, down = walk(fresh_database, config)
    assert [*reversed(up[:-1])] == down


def test_a_new_migration_with_an_empty_downgrade_fails(fresh_database: str, tmp_path: Path) -> None:
    config = _with_url(_scripts_with(tmp_path, "    pass"), fresh_database)
    up, down = walk(fresh_database, config)
    assert [*reversed(up[:-1])] != down
    assert "extras" in tables(down[0])  # the table the new migration made is still there after "undoing" it


def _fetch(url: str, sql: str) -> list[tuple[object, ...]]:
    async def go(conn: asyncpg.Connection) -> list[tuple[object, ...]]:
        return [tuple(r) for r in await conn.fetch(sql)]

    return _connected(url, go)


def _folder_and_file(url: str) -> None:
    _run(url, "INSERT INTO music_folders (path, label, added_by) VALUES ('rock', 'Rock', 'tester')")
    _run(
        url,
        "INSERT INTO music_files (folder_id, path, size, mtime_ns, title) "
        "SELECT folder_id, 'a.flac', 1, 2, 'A' FROM music_folders",
    )


def test_a_file_is_unique_in_its_folder_and_goes_with_the_folder(fresh_database: str) -> None:
    command.upgrade(alembic_config(fresh_database), "head")
    _folder_and_file(fresh_database)
    with pytest.raises(asyncpg.UniqueViolationError):
        _folder_and_file(fresh_database)  # the same folder path and the same file again
    _run(fresh_database, "DELETE FROM music_folders")
    assert _fetch(fresh_database, "SELECT count(*) FROM music_files") == [(0,)]


def test_deleting_a_song_leaves_its_file_in_the_index_as_not_imported(fresh_database: str) -> None:
    command.upgrade(alembic_config(fresh_database), "head")
    _folder_and_file(fresh_database)
    _run(
        fresh_database,
        "INSERT INTO songs (song_id, status, doc) "
        "VALUES ('00000000-0000-0000-0000-000000000001', 'completed', '{\"title\": \"A\"}')",
    )
    _run(fresh_database, "UPDATE music_files SET song_id = '00000000-0000-0000-0000-000000000001'")
    _run(fresh_database, "DELETE FROM songs")
    assert _fetch(fresh_database, "SELECT song_id FROM music_files") == [(None,)]


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"MUSIC_ROOT": "/music"}, [(".", "Music", "setup")]),
        ({"MUSIC_ROOT": "/music", "MUSIC_AUTO_ADD": "0"}, []),
        ({}, []),
    ],
)
def test_the_mounted_music_folder_becomes_the_first_folder(
    fresh_database: str, monkeypatch: pytest.MonkeyPatch, env: dict[str, str], expected: list[tuple[str, ...]]
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    command.upgrade(alembic_config(fresh_database), "head")
    assert _fetch(fresh_database, "SELECT path, label, added_by FROM music_folders") == expected


def test_migration_0013_flags_the_files_already_indexed_with_a_placeholder_name(fresh_database: str) -> None:
    config = alembic_config(fresh_database)
    command.upgrade(config, "0012")
    _run(fresh_database, "INSERT INTO music_folders (path, label, added_by) VALUES ('Disc', 'Disc', 'tester')")
    rows = [
        ("a.mp3", "Track 01", "The Invented Band"),
        ("b.mp3", "01 - Track 1", "The Invented Band"),
        ("c.mp3", "Paper Lanterns", None),
        ("d.mp3", "Paper Lanterns", "Unknown Artist"),
        ("e.mp3", "Paper Lanterns", "The Invented Band"),
        ("f.mp3", "Trackside Blues", "The Invented Band"),
    ]

    async def insert(conn: asyncpg.Connection) -> None:
        for row in rows:
            await conn.execute(
                "INSERT INTO music_files (folder_id, path, size, mtime_ns, title, artist) "
                "SELECT folder_id, $1, 1, 1, $2, $3 FROM music_folders",
                *row,
            )

    _connected(fresh_database, insert)
    command.upgrade(config, "0013")

    async def flagged(conn: asyncpg.Connection) -> list[str]:
        return [r["path"] for r in await conn.fetch("SELECT path FROM music_files WHERE name_unknown ORDER BY path")]

    assert _connected(fresh_database, flagged) == ["a.mp3", "b.mp3", "c.mp3", "d.mp3"]
