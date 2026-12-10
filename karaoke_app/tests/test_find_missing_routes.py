"""Find what's missing, through the API (real Postgres, a fake internet): who sees it, cancel, resume and restarts."""

import asyncio
import logging
import time
from collections.abc import Generator
from pathlib import Path
from typing import TypedDict, cast

import httpx
import pytest
from conftest import HOST_SESSION
from fastapi import FastAPI
from fastapi.testclient import TestClient
from music_files import PNG, make_wav
from sqlalchemy import text

import deps
import find_missing_job
import lookups
import main
from db import make_engine, make_sessions
from find_missing import Lookup, Perform
from find_missing_store import RunStore

URL = "/api/v1/find-missing"


class RunBody(TypedDict):
    state: str
    queued: int
    done: int
    found: int
    not_found: int
    failed: int
    remaining: int
    paused_until: str | None


class Status(TypedDict):
    online: bool
    run: RunBody | None


class Internet:
    def __init__(self) -> None:
        self.down = False
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            return httpx.Response(500)
        if request.url.host == "lrclib.net":
            return httpx.Response(200, json=[])
        if request.url.host == "musicbrainz.org":
            recording = {"score": 100, "length": 2000, "releases": [{"id": "rel-1", "title": "First Light"}]}
            return httpx.Response(200, json={"recordings": [recording]})
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})


@pytest.fixture
def internet() -> Internet:
    return Internet()


@pytest.fixture
def api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database_url: str, internet: Internet, client: TestClient
) -> Generator[TestClient]:
    assert isinstance(client.app, FastAPI)
    del client
    root = tmp_path / "music"
    make_wav(root / "Disc" / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", seconds=2.0)

    async def empty() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE music_folders, songs, find_missing_runs CASCADE"))
        await engine.dispose()

    asyncio.run(empty())
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    monkeypatch.setattr(lookups.LRCLIB, "interval", 0)
    monkeypatch.setattr(lookups.MUSICBRAINZ, "interval", 0)
    app = main.app
    app.dependency_overrides[deps.get_lookup_client] = lambda: internet.client
    with TestClient(app) as test_client:
        test_client.headers.update(HOST_SESSION)
        folder = test_client.post("/api/v1/music/folders", json={"path": "Disc"}).json()["folder_id"]
        job = test_client.post("/api/v1/music/scan", json={"folder_id": folder}).json()["job_id"]
        until(lambda: test_client.get(f"/api/v1/music/scan/{job}").json()["state"] != "running")
        yield test_client


def until(done: object, seconds: float = 10.0) -> None:
    assert callable(done)
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def status(api: TestClient) -> Status:
    return cast("Status", api.get(URL).json())


def run_of(api: TestClient) -> RunBody:
    run = status(api)["run"]
    assert run is not None
    return run


def finished(api: TestClient) -> None:
    until(lambda: run_of(api)["state"] == "done")


def test_a_host_starts_it_and_any_device_sees_the_counts(api: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    assert status(api) == {"online": True, "run": None}
    caplog.set_level(logging.INFO)
    assert api.post(URL).status_code == 202
    finished(api)
    api.cookies.clear()
    api.headers.pop("Cookie")
    run = run_of(api)
    assert (run["queued"], run["done"], run["found"], run["not_found"], run["failed"], run["remaining"]) == (
        2,
        2,
        1,
        1,
        0,
        0,
    )
    assert "find missing" in caplog.text
    assert "Lanterns" not in caplog.text
    assert "lanterns" not in caplog.text


def test_it_can_be_cancelled_and_resumed(api: TestClient, internet: Internet) -> None:
    internet.down = True  # every lookup now waits to be tried again
    assert api.post(URL).status_code == 202
    assert api.post(URL).status_code == 409
    cancelled = api.post(f"{URL}/cancel")
    assert cancelled.status_code == 200
    assert (cancelled.json()["run"]["state"], cancelled.json()["run"]["remaining"]) == ("cancelled", 2)
    assert api.post(f"{URL}/cancel").status_code == 409
    internet.down = False
    assert api.post(f"{URL}/resume").status_code == 202
    finished(api)
    assert run_of(api)["remaining"] == 0
    assert api.post(f"{URL}/resume").status_code == 409


def test_online_lookups_switched_off_stop_it(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENRICH_ONLINE", "0")
    assert api.post(URL).status_code == 503
    assert api.post(f"{URL}/resume").status_code == 503
    assert status(api) == {"online": False, "run": None}


def test_a_run_the_last_process_left_going_carries_on(
    database_url: str, monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    asked: list[Lookup] = []

    async def perform(lookup: Lookup) -> bool:
        asked.append(lookup)
        return True

    def make(given: FastAPI) -> Perform:
        assert given.state.catalog is not None  # the lookups of a restarted run use the new app's database
        return perform

    async def leave_a_run() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE find_missing_runs CASCADE"))
        await RunStore(make_sessions(engine)).create([Lookup("file", "1", "lyrics")])
        await engine.dispose()

    asyncio.run(leave_a_run())
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr(find_missing_job, "lookups_for_app", make)
    with TestClient(app) as restarted:
        finished(restarted)
    assert asked == [Lookup("file", "1", "lyrics")]


def test_the_cover_a_lookup_found_is_shown_and_imported(api: TestClient) -> None:
    api.post(URL)
    finished(api)
    [file] = api.get("/api/v1/music/files").json()["files"]
    assert (file["art_from"], file["album"]) == ("online", "First Light")
    art = api.get("/api/v1/music/art", params={"path": file["root_path"]})
    assert (art.status_code, art.content) == (200, PNG)
    [done] = api.post("/api/v1/music/files/import", json={"ids": [file["file_id"]]}).json()["results"]
    assert api.get(f"/api/v1/songs/{done['song_id']}/cover").content == PNG
