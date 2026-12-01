"""POST /api/v1/music/import: chosen songs from the music folder go into the catalog like an upload."""

import asyncio
import hashlib
import importlib
from collections.abc import Callable
from pathlib import Path

import pytest
from audio_fixtures import synth_wav
from fakes import FakeCatalog, FakePublisher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import use_catalog
from music_files import PNG, make_wav
from sqlalchemy import text

import deps
from db import make_engine
from enrich import Enricher
from lookups import RateLimiter
from music_scan import MusicScanner
from settings import get_settings
from shared.schemas.lyrics_event import LyricsEvent, LyricsEventStatus
from shared.utils.minio import MinioClient
from store import SongStore

URL = "/api/v1/music/import"
SOUND = synth_wav(1.0)
LANTERNS = "Invented Band/lanterns.wav"


@pytest.fixture
def music(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "music"
    make_wav(root / LANTERNS, title="Paper Lanterns", artist="The Invented Band", art=PNG, sound=SOUND)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    return root


@pytest.fixture
def catalog_rows(database_url: str) -> Callable[[], int]:
    """How many songs the real catalog holds now (it starts empty: the database lives for the whole run)."""

    async def count() -> int:
        engine = make_engine(database_url)
        try:
            async with engine.connect() as conn:
                return int((await conn.execute(text("SELECT count(*) FROM songs"))).scalar_one())
        finally:
            await engine.dispose()

    async def empty() -> None:
        engine = make_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE songs CASCADE"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    return lambda: asyncio.run(count())


@pytest.fixture
def catalog(client: TestClient) -> FakeCatalog:
    fake = FakeCatalog()
    use_catalog(client, fake)
    return fake


@pytest.mark.asyncio
async def test_a_song_is_imported_like_an_upload(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore, publisher: FakePublisher
) -> None:
    response = client.post(URL, json={"paths": [LANTERNS]})
    assert response.status_code == 200
    [result] = response.json()["results"]
    assert (result["path"], result["status"], result["reason"]) == (LANTERNS, "imported", None)

    row = catalog.songs[result["song_id"]]
    assert row.source_ref == f"file:{hashlib.sha256((music / LANTERNS).read_bytes()).hexdigest()}"
    assert (row.doc.title, row.doc.artist, row.doc.has_cover) == ("Paper Lanterns", "The Invented Band", True)
    assert await store.get_cover(result["song_id"]) == (PNG, "image/png")
    assert [c.song_id for c in publisher.commands()] == [result["song_id"]], "it goes on to separation and notes"


@pytest.mark.usefixtures("music", "catalog")
def test_another_site_cannot_start_an_import(client: TestClient) -> None:
    response = client.post(URL, json={"paths": [LANTERNS]}, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_importing_the_same_file_again_returns_the_song(
    client: TestClient, music: Path, catalog: FakeCatalog, publisher: FakePublisher
) -> None:
    first = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]
    (music / "copy.wav").write_bytes((music / LANTERNS).read_bytes())  # the same audio under another name
    second, third = client.post(URL, json={"paths": [LANTERNS, "copy.wav"]}).json()["results"]
    assert (second["status"], second["song_id"]) == ("already_there", first["song_id"])
    assert (third["status"], third["song_id"]) == ("already_there", first["song_id"])
    assert len(catalog.songs) == 1
    assert len(publisher.commands()) == 1, "an existing song is not processed again"


@pytest.mark.integration
@pytest.mark.usefixtures("music")
def test_importing_twice_on_real_postgres_and_minio(
    minio_storage: MinioClient,
    database_url: str,
    catalog_rows: Callable[[], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The app on a real Postgres and MinIO: the second import of a file adds no row, no object and no command."""
    monkeypatch.setenv("DATABASE_URL", database_url)
    publisher = FakePublisher()
    app = importlib.import_module("main").app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[deps.get_publisher] = lambda: publisher
    try:
        with TestClient(app) as client:
            first = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]
            again = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]
    finally:
        app.dependency_overrides.clear()
    assert first["status"] == "imported"
    assert (again["status"], again["song_id"]) == ("already_there", first["song_id"])
    assert catalog_rows() == 1
    assert len(asyncio.run(minio_storage.list_objects(get_settings().source_bucket))) == 3  # audio, manifest, cover
    assert len(publisher.commands()) == 1


@pytest.mark.asyncio
async def test_timed_lyrics_beside_the_file_go_in_with_the_song(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore, publisher: FakePublisher
) -> None:
    (music / LANTERNS).with_suffix(".lrc").write_text("[00:01.00]paper lanterns\n[00:02.50]drifting home\n")
    song_id = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]["song_id"]
    assert [(i.text, i.start) for i in await store.get_lyrics(song_id)] == [("paper lanterns", 1.0), ("drifting home", 2.5)]
    assert catalog.songs[song_id].doc.has_lyrics
    events = [m for t, m, _ in publisher.sent if t == get_settings().lyrics_events_topic]
    assert [(e.song_id, e.status) for e in events if isinstance(e, LyricsEvent)] == [(song_id, LyricsEventStatus.COMPLETE)]


@pytest.mark.asyncio
async def test_untimed_lyrics_in_the_tags_are_kept_as_plain_lyrics(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore
) -> None:
    make_wav(
        music / "quiet.wav",
        title="Quiet Orbit",
        artist="Night Choir",
        plain_lyrics="round and round\n\nand round",
        sound=SOUND,
    )
    song_id = client.post(URL, json={"paths": ["quiet.wav"]}).json()["results"][0]["song_id"]
    assert await store.get_plain_lyrics(song_id) == ["round and round", "and round"]
    assert catalog.songs[song_id].doc.has_lyrics
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.has_lyrics


@pytest.fixture
def found_online(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every enricher gets a fake internet: LRCLIB has timed lyrics for Quiet Orbit, and its cover is a PNG."""
    import httpx

    import music_routes

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "lrclib.net":
            record = {"trackName": "Quiet Orbit", "artistName": "Night Choir", "duration": 1.0, "plainLyrics": "x"}
            return httpx.Response(200, json=[{**record, "syncedLyrics": "[00:00.20]round\n[00:00.60]and round"}])
        if request.url.host == "musicbrainz.org":
            return httpx.Response(
                200, json={"recordings": [{"score": 100, "length": 1000, "releases": [{"id": "r", "title": "x"}]}]}
            )
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    monkeypatch.setattr(music_routes, "_enrichers", {})

    def fake(scanner: MusicScanner, _client: httpx.AsyncClient, _limiter: RateLimiter | None = None) -> Enricher:
        return Enricher(scanner, httpx.AsyncClient(transport=httpx.MockTransport(handle)), RateLimiter(0))

    monkeypatch.setattr(music_routes, "Enricher", fake)


@pytest.mark.usefixtures("found_online")
@pytest.mark.asyncio
async def test_what_enrichment_found_goes_in_with_the_song(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore
) -> None:
    make_wav(music / "orbit.wav", title="Quiet Orbit", artist="Night Choir", sound=SOUND)  # no lyrics, no cover
    assert client.post("/api/v1/music/enrich", json={"path": "orbit.wav"}).status_code == 200
    song_id = client.post(URL, json={"paths": ["orbit.wav"]}).json()["results"][0]["song_id"]
    assert [i.text for i in await store.get_lyrics(song_id)] == ["round", "and round"]
    assert await store.get_cover(song_id) == (PNG, "image/png")
    assert (catalog.songs[song_id].doc.has_lyrics, catalog.songs[song_id].doc.has_cover) == (True, True)


@pytest.mark.usefixtures("found_online", "catalog")
@pytest.mark.asyncio
async def test_a_file_without_a_lookup_is_imported_as_it_is(client: TestClient, music: Path, store: SongStore) -> None:
    """Importing never goes to the internet itself: only what an earlier lookup found is used."""
    make_wav(music / "orbit.wav", title="Quiet Orbit", artist="Night Choir", sound=SOUND)
    song_id = client.post(URL, json={"paths": ["orbit.wav"]}).json()["results"][0]["song_id"]
    assert await store.get_lyrics(song_id) == []
    assert await store.get_cover(song_id) is None
