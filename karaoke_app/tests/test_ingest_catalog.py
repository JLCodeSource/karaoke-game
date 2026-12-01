"""POST /api/v1/songs with the catalog: rows with file hashes, and source_ref making uploads idempotent."""

import hashlib
import importlib
import io
import json

import httpx2
import pytest
from audio_fixtures import WAV, synth_mp3
from conftest import API_KEY
from fakes import FakeCatalog, FakePublisher, FakeStorage
from fastapi.testclient import TestClient
from helpers import use_catalog

from catalog import Catalog, Song
from shared.config import SOURCE_BUCKET

URL = "/api/v1/songs"
AUDIO = WAV  # real (synthesised) audio: the API checks that the content is the type it claims
VOCALS, BACKING = synth_mp3(3), synth_mp3(4)
HEADERS = {"X-API-Key": API_KEY}


def upload(client: TestClient, source_ref: str | None = None, **extra: tuple[str, bytes]) -> httpx2.Response:
    files: dict[str, tuple[str, io.BytesIO]] = {
        "manifest": ("manifest.json", io.BytesIO(json.dumps({"title": "Test Tune", "artist": "Band"}).encode())),
        "audio": ("tune.wav", io.BytesIO(AUDIO)),
    }
    for name, (filename, data) in extra.items():
        files[name] = (filename, io.BytesIO(data))
    form = {"source_ref": source_ref} if source_ref is not None else {}
    return client.post(URL, files=files, data=form, headers=HEADERS)


@pytest.fixture
def fake_catalog() -> FakeCatalog:
    return FakeCatalog()


@pytest.fixture
def cat_client(client: TestClient, fake_catalog: FakeCatalog) -> TestClient:
    use_catalog(client, fake_catalog)
    return client


def test_ingest_records_the_song_with_file_hashes(cat_client: TestClient, fake_catalog: FakeCatalog) -> None:
    response = upload(cat_client, "yt:abc123")
    assert response.status_code == 201
    body = response.json()
    assert body["existing"] is False
    row = fake_catalog.songs[body["song_id"]]
    assert (row.source_ref, row.doc.title, row.doc.artist) == ("yt:abc123", "Test Tune", "Band")
    assert row.doc.files["source"].sha256 == hashlib.sha256(AUDIO).hexdigest()
    assert row.doc.files["source"].size == len(AUDIO)


def test_stems_are_recorded_too(cat_client: TestClient, fake_catalog: FakeCatalog) -> None:
    body = upload(cat_client, vocals=("v.mp3", VOCALS), accompaniment=("a.mp3", BACKING)).json()
    files = fake_catalog.songs[body["song_id"]].doc.files
    assert files["vocals"].sha256 == hashlib.sha256(VOCALS).hexdigest()
    assert files["accompaniment"].size == len(BACKING)
    song_id = body["song_id"]
    assert (files["vocals"].key, files["accompaniment"].key) == (
        f"{song_id}_supplied_vocals.mp3",
        f"{song_id}_supplied_accompaniment.mp3",
    )


def test_same_source_ref_returns_the_first_song(
    cat_client: TestClient, fake_catalog: FakeCatalog, storage: FakeStorage, publisher: FakePublisher
) -> None:
    first = upload(cat_client, "yt:abc123").json()
    objects_after_first = len(storage.objects)
    commands_after_first = len(publisher.sent)
    again = upload(cat_client, "yt:abc123")
    assert again.status_code == 200
    body = again.json()
    assert (body["song_id"], body["existing"], body["command"]) == (first["song_id"], True, None)
    assert len(fake_catalog.songs) == 1
    assert len(storage.objects) == objects_after_first  # nothing stored twice
    assert len(publisher.sent) == commands_after_first  # nothing processed twice


def test_without_source_ref_every_upload_is_new(cat_client: TestClient, fake_catalog: FakeCatalog) -> None:
    assert upload(cat_client).json()["song_id"] != upload(cat_client).json()["song_id"]
    assert len(fake_catalog.songs) == 2


@pytest.mark.parametrize("bad", ["has space", "../etc", "x" * 201, "-leading-dash"])
def test_odd_source_refs_are_rejected(cat_client: TestClient, bad: str) -> None:
    assert upload(cat_client, bad).status_code == 422


def test_a_race_on_the_same_source_ref_keeps_the_first(
    cat_client: TestClient, fake_catalog: FakeCatalog, storage: FakeStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = upload(cat_client, "yt:race").json()
    real_lookup = fake_catalog.get_by_source_ref
    calls = {"n": 0}

    async def miss_once(ref: str) -> Song | None:  # the second request checked before the first had been written
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_lookup(ref)

    monkeypatch.setattr(fake_catalog, "get_by_source_ref", miss_once)
    before = {k for k in storage.objects if k[0] == SOURCE_BUCKET}
    again = upload(cat_client, "yt:race")
    assert (again.status_code, again.json()["song_id"]) == (200, first["song_id"])
    assert {k for k in storage.objects if k[0] == SOURCE_BUCKET} == before  # the duplicate's objects were removed


def test_failed_queueing_removes_the_catalog_row(
    cat_client: TestClient, fake_catalog: FakeCatalog, publisher: FakePublisher
) -> None:
    publisher.fail = True
    assert upload(cat_client, "yt:abc").status_code == 503
    assert fake_catalog.songs == {}


def test_with_a_real_postgres(database_url: str, monkeypatch: pytest.MonkeyPatch, storage: FakeStorage) -> None:
    """The app's own catalog (opened at startup from DATABASE_URL) makes a repeated upload return the first song."""
    import asyncio

    from fakes import FakePublisher as Publisher

    from db import make_engine, make_sessions
    from settings import get_settings
    from store import SongStore

    monkeypatch.setenv("DATABASE_URL", database_url)
    deps = importlib.import_module("deps")
    app = importlib.import_module("main").app
    app.dependency_overrides[deps.get_store] = lambda: SongStore(storage, get_settings())
    app.dependency_overrides[deps.get_publisher] = Publisher
    ref = f"yt:{hashlib.sha256(database_url.encode()).hexdigest()[:10]}"
    try:
        with TestClient(app) as client:
            first, second = upload(client, ref), upload(client, ref)
    finally:
        app.dependency_overrides.clear()
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["song_id"] == second.json()["song_id"]

    async def check() -> None:
        engine = make_engine(database_url)
        real = Catalog(make_sessions(engine))
        row = await real.get_by_source_ref(ref)
        assert row is not None
        assert row.doc.files["source"].sha256 == hashlib.sha256(AUDIO).hexdigest()
        await real.delete(row.song_id)
        await engine.dispose()

    asyncio.run(check())
