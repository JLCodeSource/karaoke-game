"""Backfill: songs stored before the catalog existed get catalog rows (in-memory storage, real Postgres)."""

import asyncio
import hashlib
import uuid

from fakes import FakeStorage

from backfill import backfill
from catalog import Catalog
from db import make_engine, make_sessions
from settings import get_settings
from shared.schemas.song_package import SongManifest
from store import SongStore


def test_backfill_adds_missing_songs_once(database_url: str, storage: FakeStorage) -> None:
    store = SongStore(storage, get_settings())

    async def run() -> None:
        ids = [str(uuid.uuid4()) for _ in range(2)]
        await store.put_song(ids[0], SongManifest(title="Open Strings", artist="Ensemble"), b"audio-one", ".mp3")
        await store.put_song(ids[1], SongManifest(title="Second"), b"audio-two", ".wav")
        engine = make_engine(database_url)
        catalog = Catalog(make_sessions(engine))
        try:
            first = await backfill(store, catalog)
            again = await backfill(store, catalog)
            row = await catalog.get(ids[0])
            assert row is not None
            assert (row.doc.title, row.doc.artist, row.status) == ("Open Strings", "Ensemble", "queued")
            assert row.doc.files["source"].sha256 == hashlib.sha256(b"audio-one").hexdigest()
            assert (first.added, again.added, again.skipped) == (2, 0, 2)
            for song_id in ids:
                await catalog.delete(song_id)
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_one_bad_song_does_not_stop_the_rest(database_url: str, storage: FakeStorage) -> None:
    store = SongStore(storage, get_settings())

    async def run() -> None:
        good, bad = str(uuid.uuid4()), str(uuid.uuid4())
        await store.put_song(good, SongManifest(title="Good"), b"a", ".mp3")
        stored_bad = await store.put_song(bad, SongManifest(title="Bad"), b"b", ".mp3")
        del storage.objects[(get_settings().source_bucket, stored_bad.audio_key)]  # audio lost
        engine = make_engine(database_url)
        catalog = Catalog(make_sessions(engine))
        try:
            result = await backfill(store, catalog)
            assert (result.added, result.failed) == (1, 1)
            await catalog.delete(good)
        finally:
            await engine.dispose()

    asyncio.run(run())
