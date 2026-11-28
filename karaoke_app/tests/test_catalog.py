"""The Postgres catalog against a real database (skipped without TEST_DATABASE_URL)."""

import importlib
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from catalog import Catalog, Song, SongDoc, SongStatus, StoredFile
from db import alembic_config

SHA = "a" * 64


def doc(title: str, artist: str | None = "Test Ensemble", **extra: object) -> SongDoc:
    return SongDoc.model_validate({"title": title, "artist": artist, **extra})


@pytest.mark.asyncio
async def test_add_get_and_documents_round_trip(catalog: Catalog) -> None:
    song_id = uuid.uuid4()
    files = {"source": StoredFile(key=f"{song_id}.mp3", sha256=SHA, size=10)}
    await catalog.add(song_id, doc("Open Strings", files=files, tempo=120), source_ref="ref-1")
    song = await catalog.get(song_id)
    assert song is not None
    assert (song.status, song.source_ref) == ("queued", "ref-1")
    assert song.doc.files["source"].sha256 == SHA
    assert song.doc.model_extra == {"tempo": 120}  # unknown fields are kept
    by_ref = await catalog.get_by_source_ref("ref-1")
    assert by_ref is not None
    assert by_ref.song_id == song_id
    assert await catalog.get(uuid.uuid4()) is None


@pytest.mark.asyncio
async def test_source_ref_and_song_id_are_unique(catalog: Catalog) -> None:
    first = uuid.uuid4()
    await catalog.add(first, doc("A"), source_ref="same")
    with pytest.raises(IntegrityError):
        await catalog.add(uuid.uuid4(), doc("B"), source_ref="same")
    with pytest.raises(IntegrityError):
        await catalog.add(first, doc("C"))
    await catalog.add(uuid.uuid4(), doc("D"))  # no source_ref is fine, more than once
    await catalog.add(uuid.uuid4(), doc("E"))


@pytest.mark.asyncio
async def test_status_and_document_updates(catalog: Catalog) -> None:
    song_id = uuid.uuid4()
    await catalog.add(song_id, doc("Open Strings"))
    assert await catalog.set_status(song_id, "completed")
    updated = await catalog.update_doc(song_id, lyric_offset=1.5, processing={"separation": "v2"})
    assert updated is not None
    assert (updated.lyric_offset, updated.processing, updated.title) == (1.5, {"separation": "v2"}, "Open Strings")
    song = await catalog.get(song_id)
    assert song is not None
    assert (song.status, song.doc.lyric_offset) == ("completed", 1.5)
    assert not await catalog.set_status(uuid.uuid4(), "failed")
    assert await catalog.update_doc(uuid.uuid4(), notes="x") is None
    await catalog.delete(song_id)
    assert await catalog.get(song_id) is None


@pytest.mark.asyncio
async def test_search_filters_sorts_and_pages(catalog: Catalog) -> None:
    now = datetime.now(UTC)
    rows: list[tuple[str, str, SongStatus]] = [
        ("Paper Lanterns", "The Invented Band", "completed"),
        ("Glass Harbour", "The Invented Band", "processing"),
        ("Quiet Orbit", "Night Choir", "completed"),
    ]
    for age, (title, artist, status) in enumerate(rows):
        await catalog.add(uuid.uuid4(), doc(title, artist), status=status, created_at=now - timedelta(minutes=age))

    async def titles(search: Awaitable[tuple[list[Song], int]]) -> list[str]:
        songs, _ = await search
        return [s.doc.title for s in songs]

    assert await titles(catalog.search()) == ["Paper Lanterns", "Glass Harbour", "Quiet Orbit"]  # newest first
    assert await titles(catalog.search(q="invented", sort="title")) == ["Glass Harbour", "Paper Lanterns"]
    assert await titles(catalog.search(q="LANTERN")) == ["Paper Lanterns"]
    assert await titles(catalog.search(artist="night choir")) == ["Quiet Orbit"]
    assert await titles(catalog.search(status="completed", sort="oldest")) == ["Quiet Orbit", "Paper Lanterns"]
    page, total = await catalog.search(sort="title", limit=1, offset=1)
    assert ([s.doc.title for s in page], total) == (["Paper Lanterns"], 3)


@pytest.mark.asyncio
async def test_search_by_source_ref(catalog: Catalog) -> None:
    await catalog.add(uuid.uuid4(), doc("A"), source_ref="abc")
    songs, total = await catalog.search(source_ref="abc")
    assert (total, songs[0].doc.title) == (1, "A")


@pytest.mark.asyncio
async def test_migrations_match_the_models(database_url: str) -> None:
    """Autogenerate finds nothing to do: the migration files and the models agree."""
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext

    from catalog import Base
    from db import make_engine

    for module in ("performances", "players", "singing_queue"):  # every module with tables: not left to test order
        importlib.import_module(module)
    engine = make_engine(database_url)
    async with engine.connect() as conn:
        diff = await conn.run_sync(lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata))
    await engine.dispose()
    assert alembic_config(database_url).get_main_option("script_location")
    assert diff == []


@pytest.mark.usefixtures("minio_storage")  # startup opens a store on it
def test_app_migrates_and_opens_the_catalog_at_startup(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.setenv("DATABASE_URL", database_url)
    app = importlib.import_module("main").app
    with TestClient(app):
        assert isinstance(app.state.catalog, Catalog)
    monkeypatch.delenv("DATABASE_URL")
    with TestClient(app):
        assert app.state.catalog is None


@pytest.mark.asyncio
async def test_all_songs_and_songs_with_status(catalog: Catalog) -> None:
    now = datetime.now(UTC)
    statuses: list[SongStatus] = ["completed", "queued", "processing"]
    for age, status in enumerate(statuses):
        await catalog.add(uuid.uuid4(), doc(f"Song {age}"), status=status, created_at=now - timedelta(minutes=age))
    assert [s.doc.title for s in await catalog.all_songs()] == ["Song 2", "Song 1", "Song 0"]  # oldest first
    assert [s.status for s in await catalog.songs_with_status("queued", "processing")] == ["processing", "queued"]


@pytest.mark.asyncio
async def test_title_filter_delete_and_null_documents(catalog: Catalog, database_url: str) -> None:
    """Characterisation: the title filter is a case-insensitive substring, deleting a missing song is a no-op, and the
    JSONB column type passes NULL through both ways."""
    from catalog import PydanticJSONB
    from db import make_engine

    keep, drop = uuid.uuid4(), uuid.uuid4()
    await catalog.add(keep, doc("Open Strings"))
    await catalog.add(drop, doc("Other Tune"))
    songs, total = await catalog.search(title="STRINGS")
    assert ([s.song_id for s in songs], total) == ([keep], 1)
    await catalog.delete(uuid.uuid4())  # no such song: nothing happens
    await catalog.delete(drop)
    assert await catalog.get(drop) is None
    column, dialect = PydanticJSONB(), make_engine(database_url).dialect  # no connection is opened
    assert column.process_bind_param(None, dialect) is None
    assert column.process_result_value(None, dialect) is None
