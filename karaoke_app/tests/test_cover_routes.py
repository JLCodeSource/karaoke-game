"""The cover backfill job over HTTP: started at once, polled by id, one at a time, API key only."""

import asyncio
import importlib
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
from audio_fixtures import synth_wav
from conftest import AUTH
from fakes import FakeCatalog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import use_catalog
from music_files import PNG, make_wav
from sqlalchemy import text
from test_cover_backfill import Internet, add

import cover_routes
import deps
from catalog import Catalog
from db import make_engine, make_sessions
from settings import get_settings
from shared.json_types import JSONObject
from shared.utils.minio import MinioClient
from store import SongStore

HEADERS = AUTH  # the key for the scripts' routes, a host for the rest
BACKFILL = "/api/v1/covers/backfill"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cover_routes, "LOOKUP_INTERVAL", 0)


@pytest.fixture
def catalog(client: TestClient) -> FakeCatalog:
    fake = FakeCatalog()
    use_catalog(client, fake)
    return fake


def use_internet(client: TestClient, internet: Internet) -> None:
    assert isinstance(client.app, FastAPI)
    client.app.dependency_overrides[deps.get_lookup_client] = lambda: internet.client


def wait_for_job(client: TestClient, job_id: str, seconds: float = 10.0) -> JSONObject:
    deadline = time.monotonic() + seconds
    while True:
        body: JSONObject = client.get(f"{BACKFILL}/{job_id}", headers=HEADERS).json()
        if body["state"] != "running" or time.monotonic() > deadline:
            return body
        time.sleep(0.02)


def run_backfill(client: TestClient) -> JSONObject:
    started = client.post(BACKFILL, headers=HEADERS)
    assert started.status_code == 202
    assert started.headers["Location"] == f"{BACKFILL}/{started.json()['job_id']}"
    return wait_for_job(client, started.json()["job_id"])


@pytest.mark.asyncio
async def test_the_job_fills_covers_from_the_folder_and_the_internet_and_is_safe_to_repeat(
    client: TestClient, store: SongStore, catalog: FakeCatalog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSIC_ROOT", str(tmp_path))
    file = make_wav(tmp_path / "orbit.wav", title="Quiet Orbit", art=PNG, sound=synth_wav(0.3))
    in_folder = await add(store, catalog, file.read_bytes(), "Quiet Orbit")
    online = await add(store, catalog, synth_wav(0.2), "Glass Harbour")
    internet = Internet()
    use_internet(client, internet)
    done = run_backfill(client)
    assert done["state"] == "done"
    assert (done["total"], done["processed"]) == (2, 2)
    assert (done["from_folder"], done["found_online"], done["not_found"], done["failed"]) == (1, 1, 0, 0)
    results = done["results"]
    assert isinstance(results, list)
    assert {(r["title"], r["outcome"]) for r in results if isinstance(r, dict)} == {
        ("Quiet Orbit", "from_folder"),
        ("Glass Harbour", "found_online"),
    }
    for song_id in (in_folder, online):
        assert client.get(f"/api/v1/songs/{song_id}/cover").content == PNG
    asked = len(internet.hosts)
    again = run_backfill(client)
    assert (again["skipped"], again["found_online"]) == (2, 0)
    assert len(internet.hosts) == asked  # nothing was asked again


@pytest.mark.usefixtures("catalog")
def test_a_job_that_is_not_there_is_a_404(client: TestClient) -> None:
    assert client.get(f"{BACKFILL}/{uuid.uuid4().hex}", headers=HEADERS).status_code == 404


def test_without_a_catalog_there_is_nothing_to_backfill(client: TestClient) -> None:
    assert client.post(BACKFILL, headers=HEADERS).status_code == 503


@pytest.mark.asyncio
async def test_with_online_lookups_off_the_folder_is_still_used(
    client: TestClient, store: SongStore, catalog: FakeCatalog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSIC_ROOT", str(tmp_path))
    monkeypatch.setenv("ENRICH_ONLINE", "0")
    file = make_wav(tmp_path / "orbit.wav", title="Quiet Orbit", art=PNG, sound=synth_wav(0.3))
    await add(store, catalog, file.read_bytes(), "Quiet Orbit")
    await add(store, catalog, synth_wav(0.2), "Glass Harbour")
    internet = Internet()
    use_internet(client, internet)
    done = run_backfill(client)
    assert (done["from_folder"], done["not_found"], internet.hosts) == (1, 1, [])


async def _seed(url: str, store: SongStore, folder: Path) -> tuple[str, str]:
    engine = make_engine(url)
    try:
        async with engine.begin() as conn:  # the test database lives for the whole run: start from no songs
            await conn.execute(text("TRUNCATE songs CASCADE"))
        real = Catalog(make_sessions(engine))
        file = make_wav(folder / "orbit.wav", title="Quiet Orbit", art=PNG, sound=synth_wav(0.3))
        return (
            await add(store, real, file.read_bytes(), "Quiet Orbit"),
            await add(store, real, synth_wav(0.2), "Glass Harbour"),
        )
    finally:
        await engine.dispose()


@pytest.mark.integration
def test_the_job_on_the_real_servers(
    minio_storage: MinioClient, database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real Postgres and MinIO: a folder cover, an online one, progress while it runs, and one job at a time."""
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("MUSIC_ROOT", str(tmp_path))
    store = SongStore(minio_storage, get_settings())
    in_folder, online = asyncio.run(_seed(database_url, store, tmp_path))
    asked, release = threading.Event(), threading.Event()
    internet = Internet()

    async def handle(request: httpx.Request) -> httpx.Response:
        asked.set()
        await asyncio.to_thread(release.wait, 30)
        return internet.handle(request)

    app = importlib.import_module("main").app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[deps.get_lookup_client] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    try:
        with TestClient(app) as client:
            started = client.post(BACKFILL, headers=HEADERS)
            assert started.status_code == 202
            job_id = started.json()["job_id"]
            assert asked.wait(30)
            midway = client.get(f"{BACKFILL}/{job_id}", headers=HEADERS).json()
            assert (midway["state"], midway["total"]) == ("running", 2)
            assert client.post(BACKFILL, headers=HEADERS).status_code == 409
            release.set()
            done = wait_for_job(client, job_id, 30)
    finally:
        app.dependency_overrides.clear()
    assert (done["state"], done["from_folder"], done["found_online"], done["failed"]) == ("done", 1, 1, 0)
    for song_id in (in_folder, online):
        assert asyncio.run(store.get_cover(song_id)) == (PNG, "image/png")
