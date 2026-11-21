"""The Postgres catalog against a real database (skipped without TEST_DATABASE_URL)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from catalog import Catalog, SongDoc, StoredFile
from db import alembic_config

SHA = "a" * 64


def doc(title: str, artist: str | None = "Test Ensemble", **extra: object) -> SongDoc:
    return SongDoc(title=title, artist=artist, **extra)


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
    assert (await catalog.get_by_source_ref("ref-1")).song_id == song_id  # type: ignore[union-attr]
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
    rows = [
        ("Bohemian Rhapsody", "Queen", "completed"),
        ("Radio Ga Ga", "Queen", "processing"),
        ("Hello", "Adele", "completed"),
    ]
    for age, (title, artist, status) in enumerate(rows):
        await catalog.add(uuid.uuid4(), doc(title, artist), status=status, created_at=now - timedelta(minutes=age))  # type: ignore[arg-type]

    async def titles(**kw: object) -> list[str]:
        songs, _ = await catalog.search(**kw)  # type: ignore[arg-type]
        return [s.doc.title for s in songs]

    assert await titles() == ["Bohemian Rhapsody", "Radio Ga Ga", "Hello"]  # newest first
    assert await titles(q="queen", sort="title") == ["Bohemian Rhapsody", "Radio Ga Ga"]
    assert await titles(q="RHAP") == ["Bohemian Rhapsody"]
    assert await titles(artist="adele") == ["Hello"]
    assert await titles(status="completed", sort="oldest") == ["Hello", "Bohemian Rhapsody"]
    page, total = await catalog.search(sort="title", limit=1, offset=1)
    assert ([s.doc.title for s in page], total) == (["Hello"], 3)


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

    engine = make_engine(database_url)
    async with engine.connect() as conn:
        diff = await conn.run_sync(lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata))
    await engine.dispose()
    assert alembic_config(database_url).get_main_option("script_location")
    assert diff == []


def test_app_migrates_and_opens_the_catalog_at_startup(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    from fastapi.testclient import TestClient

    monkeypatch.setenv("DATABASE_URL", database_url)
    app = importlib.import_module("main").app
    with TestClient(app):
        assert isinstance(app.state.catalog, Catalog)
    monkeypatch.delenv("DATABASE_URL")
    with TestClient(app):
        assert app.state.catalog is None
