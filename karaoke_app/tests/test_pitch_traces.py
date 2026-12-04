"""Pitch debug traces: a player page uploads what its detector saw; the coordinator lists and fetches them."""

import asyncio
import importlib
import json
import secrets
from collections.abc import Iterator

import pytest
from conftest import HOST_SESSION
from fakes import FakeStorage
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine
from pitch_traces import PitchTrace, PitchTraceStore
from settings import get_settings

FIELDS = ["t", "source", "detector", "hz", "clarity", "rms", "voiced", "smoothed_hz", "shown_midi", "target_midi", "song_time"]
URL = "/api/v1/debug/pitch-traces"
PASSWORD = secrets.token_urlsafe(16)


def synthetic_trace(frames: int = 5, source: str = "phone") -> dict[str, object]:
    """A short invented trace: a steady 220 Hz that drops out on every third frame."""
    rows = []
    for i in range(frames):
        voiced = i % 3 != 2
        hz = 220.0 if voiced else None
        rows.append(
            [i * 10.0, source, "mpm", hz, 0.9 if voiced else 0.2, 0.05, voiced, hz, 57.0 if voiced else None, 57, i / 100]
        )
    return {"version": 1, "started_at": "2026-11-25T10:00:00Z", "fields": FIELDS, "rows": rows}


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> FakeStorage:
    fake = FakeStorage()
    monkeypatch.setattr(importlib.import_module("deps"), "MinioClient", lambda: fake)
    return fake


async def wipe_players(database_url: str) -> None:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE players CASCADE"))
    await engine.dispose()


@pytest.fixture
def api(storage: FakeStorage, database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The app on a real catalog database, with a player signed in (the uploader)."""
    del storage  # only here so the fake is patched in before the app is used
    monkeypatch.setenv("DATABASE_URL", database_url)
    app = importlib.import_module("main").app
    asyncio.run(wipe_players(database_url))
    with TestClient(app, base_url="http://game.test") as client:
        assert client.post("/api/v1/players", json={"name": "ann", "password": PASSWORD}).status_code == 201
        yield client


def post(api: TestClient, body: bytes, **headers: str) -> int:
    return api.post(URL, content=body, headers={"Content-Type": "application/json", **headers}).status_code


def test_upload_list_and_fetch_round_trip(api: TestClient) -> None:
    trace = synthetic_trace(6)
    res = api.post(URL, json=trace)
    assert res.status_code == 201
    info = res.json()
    assert (info["frames"], info["sources"]) == (6, ["phone"])

    listed = api.get(URL, headers=HOST_SESSION).json()["traces"]
    assert [t["trace_id"] for t in listed] == [info["trace_id"]]
    fetched = api.get(f"{URL}/{info['trace_id']}", headers=HOST_SESSION)
    assert fetched.status_code == 200
    assert fetched.json() == trace


def test_list_is_newest_first(api: TestClient) -> None:
    first = api.post(URL, json=synthetic_trace(2)).json()["trace_id"]
    second = api.post(URL, json=synthetic_trace(3, source="laptop")).json()["trace_id"]
    assert [t["trace_id"] for t in api.get(URL, headers=HOST_SESSION).json()["traces"]] == [second, first]


def test_only_the_coordinator_reads_and_traces_are_stored_privately(api: TestClient, storage: FakeStorage) -> None:
    trace_id = api.post(URL, json=synthetic_trace()).json()["trace_id"]
    assert api.get(URL).status_code == 401
    assert api.get(f"{URL}/{trace_id}").status_code == 401
    assert api.get(URL, headers={"X-API-Key": "wrong"}).status_code == 401
    assert {bucket for bucket, _ in storage.objects} == {get_settings().pitch_traces_bucket}
    assert get_settings().pitch_traces_bucket not in {
        get_settings().recordings_bucket,
        get_settings().source_bucket,
    }, "its own bucket, so no other route can serve it"


def test_refusals(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    good = json.dumps(synthetic_trace()).encode()
    assert post(api, b"") == 422
    assert post(api, b"not json") == 422
    assert post(api, json.dumps({"fields": FIELDS}).encode()) == 422
    assert post(api, json.dumps({**synthetic_trace(), "fields": ["t"]}).encode()) == 422
    short_row = {**synthetic_trace(), "rows": [[1, "phone"]]}
    assert post(api, json.dumps(short_row).encode()) == 422
    assert post(api, good, **{"Content-Type": "text/html"}) == 415
    assert post(api, good, Origin="http://evil.test") == 403
    assert post(api, good, Origin="http://game.test") == 201
    monkeypatch.setenv("PITCH_TRACE_MAX_BYTES", str(len(good) - 1))
    assert post(api, good) == 413


def test_missing_trace_is_404(api: TestClient) -> None:
    for name in ("0" * 32, "not-an-id"):
        res = api.get(f"{URL}/{name}", headers=HOST_SESSION)
        assert (res.status_code, res.json()) == (404, {"detail": "Pitch trace not found"})


# retention: a count cap, an age cap, and a delete -------------------------------------------------------------


def trace_body(frames: int = 2) -> tuple[bytes, PitchTrace]:
    body = json.dumps(synthetic_trace(frames)).encode()
    return body, PitchTrace.model_validate_json(body)


@pytest.mark.asyncio
async def test_saving_past_the_count_cap_drops_the_oldest() -> None:
    storage = FakeStorage()
    store = PitchTraceStore(storage, "traces", max_count=3)
    saved = [await store.save(*trace_body()) for _ in range(5)]
    assert [i.trace_id for i in await store.list()] == [i.trace_id for i in reversed(saved[2:])]
    assert {key for _, key in storage.objects} == {
        key for i in saved[2:] for key in (store.trace_key(i.trace_id), store.info_key(i.trace_id))
    }, "the dropped traces leave no objects behind"


@pytest.mark.asyncio
async def test_saving_drops_traces_older_than_the_age_cap() -> None:
    now = [1000.0]
    store = PitchTraceStore(FakeStorage(), "traces", max_age_days=100 / 86400, clock=lambda: now[0])
    old = await store.save(*trace_body())
    now[0] = 1090.0
    middling = await store.save(*trace_body())
    now[0] = 1101.0  # the first is now 101 s old, the second 11 s
    fresh = await store.save(*trace_body())
    assert [i.trace_id for i in await store.list()] == [fresh.trace_id, middling.trace_id]
    assert await store.get(old.trace_id) is None


def test_the_coordinator_deletes_a_trace(api: TestClient, storage: FakeStorage) -> None:
    keep = api.post(URL, json=synthetic_trace()).json()["trace_id"]
    gone = api.post(URL, json=synthetic_trace()).json()["trace_id"]
    assert api.delete(f"{URL}/{gone}").status_code == 401
    assert api.delete(f"{URL}/{gone}", headers={"X-API-Key": "wrong"}).status_code == 401
    assert api.delete(f"{URL}/{gone}", headers=HOST_SESSION).status_code == 204
    assert [t["trace_id"] for t in api.get(URL, headers=HOST_SESSION).json()["traces"]] == [keep]
    assert api.get(f"{URL}/{gone}", headers=HOST_SESSION).status_code == 404
    assert not any(gone in key for _, key in storage.objects), "both objects are gone"
    for name in (gone, "not-an-id"):
        res = api.delete(f"{URL}/{name}", headers=HOST_SESSION)
        assert (res.status_code, res.json()) == (404, {"detail": "Pitch trace not found"})


def test_only_a_signed_in_player_uploads(api: TestClient) -> None:
    api.cookies.clear()
    res = api.post(URL, json=synthetic_trace())
    assert (res.status_code, res.json()) == (401, {"detail": "Not signed in"})
    assert api.get(URL, headers=HOST_SESSION).json() == {"traces": []}, "nothing was stored"


def test_the_caps_come_from_the_environment(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PITCH_TRACE_MAX_COUNT", "2")
    ids = [api.post(URL, json=synthetic_trace()).json()["trace_id"] for _ in range(3)]
    assert [t["trace_id"] for t in api.get(URL, headers=HOST_SESSION).json()["traces"]] == ids[:0:-1]
    monkeypatch.setenv("PITCH_TRACE_MAX_AGE_DAYS", "0")
    api.post(URL, json=synthetic_trace())
    assert [t["trace_id"] for t in api.get(URL, headers=HOST_SESSION).json()["traces"]] == [], "everything is already too old"
