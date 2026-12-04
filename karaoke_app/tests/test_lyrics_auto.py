"""Lyrics found without being asked: at ingest, when separation finishes, and on request (fake LRCLIB, invented words)."""

import asyncio
import io
import json
import threading
import time
import uuid

import httpx
import pytest
from audio_fixtures import WAV
from conftest import AUTH
from fakes import FakeCatalog, FakeStorage
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import add_song, use_catalog
from test_lrclib_words import record
from test_lyric_align import SUNG, voice
from test_lyric_alignment_api import wav_bytes

from catalog import SongDoc
from lyrics_fetch import BackfillSummary
from shared.config import SEPARATED_EVENTS_TOPIC, VOCALS_BUCKET
from shared.json_types import JSONObject
from shared.schemas.song_package import LyricItem, SongManifest
from store import SongStore
from tracker import record_event

HEADERS = AUTH  # the key for the scripts' routes, a host for the rest


def use_lrclib(client: TestClient, records: list[dict[str, object]]) -> list[httpx.Request]:
    """Make the app's LRCLIB client answer with these records; the requests it sees are returned."""
    import deps

    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=records)

    assert isinstance(client.app, FastAPI)
    client.app.dependency_overrides[deps.get_lookup_client] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return seen


@pytest.fixture
def catalog(client: TestClient) -> FakeCatalog:
    fake = FakeCatalog()
    use_catalog(client, fake)
    return fake


def ingest(client: TestClient, *, lyrics: bool = False) -> str:
    manifest = {"title": "Test Tune", "artist": "Nobody", "duration": 20.0}
    files = {"manifest": ("manifest.json", io.BytesIO(json.dumps(manifest).encode())), "audio": ("t.wav", io.BytesIO(WAV))}
    if lyrics:
        files["lyrics"] = ("lyrics.json", io.BytesIO(json.dumps([{"text": "mine", "start": 0, "duration": 1}]).encode()))
    response = client.post("/api/v1/songs", files=files, headers=HEADERS)
    assert response.status_code == 201
    return str(response.json()["song_id"])


@pytest.mark.asyncio
async def test_a_song_ingested_without_lyrics_gets_them_from_lrclib(
    client: TestClient, store: SongStore, catalog: FakeCatalog
) -> None:
    seen = use_lrclib(client, [record(word_sync=False)])
    song_id = ingest(client)
    assert [item.text for item in await store.get_lyrics(song_id)] == ["la la la", "hey ho"]
    assert catalog.songs[song_id].doc.has_lyrics
    assert len(seen) == 1


@pytest.mark.asyncio
@pytest.mark.usefixtures("catalog")
async def test_a_song_ingested_with_lyrics_is_not_looked_up(client: TestClient) -> None:
    seen = use_lrclib(client, [record()])
    ingest(client, lyrics=True)
    assert seen == []


@pytest.mark.asyncio
async def test_lookups_switched_off_leave_the_song_without_lyrics(
    client: TestClient, catalog: FakeCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENRICH_ONLINE", "0")
    seen = use_lrclib(client, [record()])
    song_id = ingest(client)
    assert (seen, catalog.songs[song_id].doc.has_lyrics) == ([], False)


@pytest.mark.asyncio
async def test_aligning_happens_when_separation_finishes(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await add_song(store, song_id, lyrics=[LyricItem(text=t, start=s - 1.7, duration=d) for t, s, d in SUNG])
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", wav_bytes(voice(SUNG)))
    assert await store.get_aligned_lyrics(song_id) is None
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"})
    assert await store.get_aligned_lyrics(song_id) is not None


@pytest.mark.asyncio
async def test_a_finished_separation_of_a_song_without_lyrics_is_fine(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await add_song(store, song_id)
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", wav_bytes(voice(SUNG)))
    assert await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"})
    assert await store.get_aligned_lyrics(song_id) is None


async def bare(store: SongStore, catalog: FakeCatalog, title: str) -> str:
    song_id = str(uuid.uuid4())
    manifest = SongManifest(title=title, artist="Nobody", duration=20.0)
    await store.put_song(song_id, manifest, b"audio", ".wav")
    await catalog.add(song_id, SongDoc(title=title, artist="Nobody", duration=20.0))
    return song_id


BACKFILL = "/api/v1/lyrics/backfill"
FETCH = "/api/v1/songs/{}/lyrics"


@pytest.mark.asyncio
async def test_lyrics_can_be_fetched_for_one_song_on_request(
    client: TestClient, store: SongStore, catalog: FakeCatalog
) -> None:
    song_id = await bare(store, catalog, "Test Tune")
    seen = use_lrclib(client, [record(word_sync=False)])
    body = client.post(FETCH.format(song_id), headers=HEADERS).json()
    assert (body["status"], body["lines"], len(seen)) == ("found", 2, 1)
    assert [item.text for item in await store.get_lyrics(song_id)] == ["la la la", "hey ho"]
    again = client.post(FETCH.format(song_id), headers=HEADERS).json()
    assert (again["status"], len(seen)) == ("already_has", 1)  # safe to repeat


@pytest.mark.asyncio
async def test_fetching_says_when_nothing_was_found(client: TestClient, store: SongStore, catalog: FakeCatalog) -> None:
    song_id = await bare(store, catalog, "Test Tune")
    use_lrclib(client, [record(duration=300.0)])
    body = client.post(FETCH.format(song_id), headers=HEADERS).json()
    assert body["status"] == "not_found"
    assert "LRCLIB" in body["reason"]


@pytest.mark.usefixtures("catalog")
def test_fetching_needs_the_key_a_known_song_and_lookups_on(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    unknown = FETCH.format(uuid.uuid4())
    assert client.post(unknown).status_code == 401
    assert client.post(unknown, headers=HEADERS).status_code == 404
    monkeypatch.setenv("ENRICH_ONLINE", "0")
    assert client.post(unknown, headers=HEADERS).status_code == 503


def run_backfill(client: TestClient, query: str = "") -> JSONObject:
    """Start a backfill and wait for its job to end: the job's final status."""
    started = client.post(f"{BACKFILL}{query}", headers=HEADERS)
    assert started.status_code == 202
    return wait_for_job(client, started.json()["job_id"])


def wait_for_job(client: TestClient, job_id: str, seconds: float = 10.0) -> JSONObject:
    deadline = time.monotonic() + seconds
    while True:
        body: JSONObject = client.get(f"{BACKFILL}/{job_id}", headers=HEADERS).json()
        if body["state"] != "running" or time.monotonic() > deadline:
            return body
        time.sleep(0.02)


@pytest.mark.asyncio
async def test_the_backfill_fills_songs_that_lack_lyrics_and_is_safe_to_repeat(
    client: TestClient, store: SongStore, catalog: FakeCatalog
) -> None:
    first, second = await bare(store, catalog, "Test Tune"), await bare(store, catalog, "Test Tune")
    seen = use_lrclib(client, [record(word_sync=False)])
    body = run_backfill(client)
    assert (body["state"], body["found"], body["not_found"], body["skipped"]) == ("done", 2, 0, 0)
    assert [bool(await store.get_lyrics(i)) for i in (first, second)] == [True, True]
    again = run_backfill(client)
    assert (again["found"], again["skipped"], len(seen)) == (0, 2, 2)


@pytest.mark.asyncio
async def test_the_backfill_does_not_ask_again_about_misses_unless_told_to(
    client: TestClient, store: SongStore, catalog: FakeCatalog
) -> None:
    song_id = await bare(store, catalog, "Test Tune")
    seen = use_lrclib(client, [record(duration=300.0)])
    assert run_backfill(client)["not_found"] == 1
    assert run_backfill(client)["skipped"] == 1
    assert len(seen) == 1
    retried = run_backfill(client, "?retry_missing=true")
    assert (retried["not_found"], len(seen)) == (1, 2)
    assert catalog.songs[song_id].doc.model_extra is not None


def test_the_backfill_needs_the_api_key_and_the_catalog(client: TestClient) -> None:
    assert client.post(BACKFILL).status_code == 401
    assert client.get(f"{BACKFILL}/{uuid.uuid4()}").status_code == 401
    assert client.post(BACKFILL, headers=HEADERS).status_code == 503  # no catalog in this app


@pytest.mark.usefixtures("catalog")
def test_a_job_nobody_started_is_not_found(client: TestClient) -> None:
    assert client.get(f"{BACKFILL}/{uuid.uuid4()}", headers=HEADERS).status_code == 404


@pytest.mark.asyncio
async def test_the_backfill_returns_at_once_shows_progress_and_runs_one_at_a_time(
    client: TestClient, store: SongStore, catalog: FakeCatalog
) -> None:
    import deps

    for _ in range(2):
        await bare(store, catalog, "Test Tune")
    asked, release = threading.Event(), threading.Event()
    lookups: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:  # the second lookup waits until the test lets it go
        lookups.append(request)
        if len(lookups) == 2:
            asked.set()
            await asyncio.to_thread(release.wait, 10)
        return httpx.Response(200, json=[record(word_sync=False)])

    assert isinstance(client.app, FastAPI)
    client.app.dependency_overrides[deps.get_lookup_client] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))

    started = client.post(BACKFILL, headers=HEADERS)  # comes back although the work is not done
    assert started.status_code == 202
    job_id = started.json()["job_id"]
    assert asked.wait(10)
    midway = client.get(f"{BACKFILL}/{job_id}", headers=HEADERS).json()
    assert (midway["state"], midway["total"], midway["processed"], midway["found"]) == ("running", 2, 1, 1)

    refused = client.post(BACKFILL, headers=HEADERS)  # one at a time, and it says which one is running
    assert refused.status_code == 409
    assert refused.json()["job_id"] == job_id

    release.set()
    done = wait_for_job(client, job_id)
    assert (done["state"], done["processed"], done["found"], done["failed"]) == ("done", 2, 2, 0)
    assert client.post(BACKFILL, headers=HEADERS).status_code == 202  # free again once it has ended


@pytest.mark.usefixtures("catalog")
def test_a_backfill_that_blows_up_ends_as_failed_and_frees_the_slot(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_: object, **__: object) -> BackfillSummary:
        msg = "catalog went away"
        raise RuntimeError(msg)

    monkeypatch.setattr("api.backfill_lyrics", boom)
    body = run_backfill(client)
    assert (body["state"], body["error"]) == ("failed", "The job failed; the server log says why")
    assert client.post(BACKFILL, headers=HEADERS).status_code == 202
