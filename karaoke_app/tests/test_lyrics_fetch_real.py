"""The lyrics fetch on a real MinIO and Postgres (the fakes are checked against them here)."""

import asyncio
import importlib
import threading
import time
import uuid

import httpx
import pytest
from conftest import API_KEY
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_lrclib_words import record

import deps
from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from lyrics_fetch import backfill_lyrics, fetch_lyrics
from settings import get_settings
from shared.schemas.song_package import SongManifest
from shared.utils.minio import MinioClient
from store import SongStore


@pytest.mark.integration
@pytest.mark.asyncio
async def test_fetching_on_real_storage_and_catalog(minio_storage: MinioClient, catalog: Catalog) -> None:
    store = SongStore(minio_storage, get_settings())
    ids: dict[str, str] = {}
    for title in ("Test Tune", "Quiet Tune"):
        manifest = SongManifest(title=title, artist="Nobody", duration=20.0)
        made = await store.put_song(f"00000000-0000-4000-8000-00000000000{len(ids) + 1}", manifest, b"audio", ".wav")
        await catalog.add(made.song_id, SongDoc(title=title, artist="Nobody", duration=20.0))
        ids[title] = made.song_id
    # LRCLIB knows one of them (the fake answers by the title asked for)
    answers = {"Test Tune": [record()], "Quiet Tune": []}

    def by_title(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answers[request.url.params["track_name"]])

    client = httpx.AsyncClient(transport=httpx.MockTransport(by_title))

    statuses = [(await fetch_lyrics(store, catalog, client, song_id)).status for song_id in ids.values()]
    assert statuses == ["found", "not_found"]
    assert [i.text for i in await store.get_lyrics(ids["Test Tune"])] == ["la la la", "hey ho"]
    stored = await store.get_song(ids["Test Tune"])
    assert stored is not None
    assert stored.has_lyrics
    found = await catalog.get(ids["Test Tune"])
    missed = await catalog.get(ids["Quiet Tune"])
    assert found is not None
    assert missed is not None
    assert found.doc.has_lyrics
    assert (missed.doc.model_extra or {})["lyrics_lookup"]["status"] == "not_found"  # survives the JSONB round trip

    again = [(await fetch_lyrics(store, catalog, client, song_id)).status for song_id in ids.values()]
    assert again == ["already_has", "not_found"]  # a song with lyrics is left alone; a miss is asked about again


@pytest.mark.integration
@pytest.mark.asyncio
async def test_plain_lyrics_on_real_storage(minio_storage: MinioClient) -> None:
    store = SongStore(minio_storage, get_settings())
    song_id = "00000000-0000-4000-8000-0000000000a1"
    await store.put_song(song_id, SongManifest(title="Test Tune"), b"audio", ".wav")
    assert await store.get_plain_lyrics(song_id) == []
    await store.put_plain_lyrics(song_id, ["la la la", "hey ho"])
    assert await store.get_plain_lyrics(song_id) == ["la la la", "hey ho"]
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.has_lyrics
    await store.delete_song(song_id)
    assert await minio_storage.list_objects(store.settings.lyrics_bucket) == []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_the_backfill_on_real_storage_and_catalog(minio_storage: MinioClient, catalog: Catalog) -> None:
    store = SongStore(minio_storage, get_settings())
    ids: dict[str, str] = {}
    for title in ("Test Tune", "Quiet Tune"):
        manifest = SongManifest(title=title, artist="Nobody", duration=20.0)
        made = await store.put_song(f"00000000-0000-4000-8000-00000000000{len(ids) + 1}", manifest, b"audio", ".wav")
        await catalog.add(made.song_id, SongDoc(title=title, artist="Nobody", duration=20.0))
        ids[title] = made.song_id
    # LRCLIB knows one of them (the fake answers by the title asked for)
    answers = {"Test Tune": [record()], "Quiet Tune": []}

    def by_title(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answers[request.url.params["track_name"]])

    client = httpx.AsyncClient(transport=httpx.MockTransport(by_title))

    first = await backfill_lyrics(store, catalog, client, interval=0)
    assert (first.found, first.not_found) == (1, 1)
    assert [i.text for i in await store.get_lyrics(ids["Test Tune"])] == ["la la la", "hey ho"]
    stored = await store.get_song(ids["Test Tune"])
    assert stored is not None
    assert stored.has_lyrics
    found = await catalog.get(ids["Test Tune"])
    missed = await catalog.get(ids["Quiet Tune"])
    assert found is not None
    assert missed is not None
    assert found.doc.has_lyrics
    assert (missed.doc.model_extra or {})["lyrics_lookup"]["status"] == "not_found"  # survives the JSONB round trip

    second = await backfill_lyrics(store, catalog, client, interval=0)
    assert (second.found, second.skipped) == (0, 2)
    third = await backfill_lyrics(store, catalog, client, interval=0, retry_missing=True)
    assert (third.not_found, third.skipped) == (1, 1)


async def _seed_catalog(url: str, store: SongStore, titles: list[str]) -> list[str]:
    """Songs in real storage and in the real catalog, none with lyrics."""
    engine = make_engine(url)
    try:
        async with engine.begin() as conn:  # the test database lives for the whole run: start from no songs
            await conn.execute(text("TRUNCATE songs CASCADE"))
        catalog = Catalog(make_sessions(engine))
        ids = []
        for title in titles:
            song_id = str(uuid.uuid4())
            await store.put_song(song_id, SongManifest(title=title, artist="Nobody", duration=20.0), b"audio", ".wav")
            await catalog.add(uuid.UUID(song_id), SongDoc(title=title, artist="Nobody", duration=20.0))
            ids.append(song_id)
        return ids
    finally:
        await engine.dispose()


@pytest.mark.integration
def test_the_backfill_job_on_the_real_servers(
    minio_storage: MinioClient, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app on a real Postgres and MinIO: the backfill returns a job id at once, shows progress, runs one at a time."""
    monkeypatch.setenv("DATABASE_URL", database_url)
    store = SongStore(minio_storage, get_settings())
    first, second = asyncio.run(_seed_catalog(database_url, store, ["Test Tune", "Quiet Tune"]))
    asked, release = threading.Event(), threading.Event()
    lookups: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        title = request.url.params["track_name"]
        lookups.append(title)
        if len(lookups) == 2:
            asked.set()
            await asyncio.to_thread(release.wait, 30)
        return httpx.Response(200, json=[record(word_sync=False)] if title == "Test Tune" else [])

    app = importlib.import_module("main").app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[deps.get_lookup_client] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    headers = {"X-API-Key": API_KEY}
    try:
        with TestClient(app) as client:
            started = client.post("/api/v1/lyrics/backfill", headers=headers)
            assert started.status_code == 202
            job_id = started.json()["job_id"]
            assert asked.wait(30)
            midway = client.get(f"/api/v1/lyrics/backfill/{job_id}", headers=headers).json()
            assert (midway["state"], midway["total"], midway["processed"]) == ("running", 2, 1)
            assert client.post("/api/v1/lyrics/backfill", headers=headers).status_code == 409
            release.set()
            deadline = time.monotonic() + 30
            while (done := client.get(f"/api/v1/lyrics/backfill/{job_id}", headers=headers).json())["state"] == "running":
                assert time.monotonic() < deadline, "the job never ended"
                time.sleep(0.1)
    finally:
        app.dependency_overrides.clear()
    assert (done["state"], done["found"], done["not_found"], done["failed"]) == ("done", 1, 1, 0)
    found = asyncio.run(store.get_song(first if lookups[0] == "Test Tune" else second))
    assert found is not None
    assert found.has_lyrics
