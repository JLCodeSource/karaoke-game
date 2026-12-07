"""The queue's HTTP API, with the real queue on a throwaway Postgres (skipped without TEST_DATABASE_URL)."""

import asyncio
import contextlib
import importlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from catalog import Catalog, SongDoc, SongStatus
from db import make_engine, make_sessions
from queue_routes import queue_events
from singing_queue import SingingQueue


@pytest_asyncio.fixture
async def parts(database_url: str) -> AsyncIterator[tuple[SingingQueue, Catalog]]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE songs CASCADE"))
    sessions = make_sessions(engine)
    yield SingingQueue(sessions), Catalog(sessions)
    await engine.dispose()


def _run(database_url: str, work: Callable[[Catalog, AsyncEngine], Awaitable[object]]) -> object:
    """Run some catalog work on its own short-lived engine (the app has its own loop and connections)."""

    async def go() -> object:
        engine = make_engine(database_url)
        try:
            return await work(Catalog(make_sessions(engine)), engine)
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def wipe(_: Catalog, engine: AsyncEngine) -> None:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs CASCADE"))

    _run(database_url, wipe)
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(importlib.import_module("main").app) as client:
        yield client


def _song(database_url: str, title: str, status: SongStatus = "completed") -> str:
    song_id = str(uuid.uuid4())
    _run(database_url, lambda catalog, _: catalog.add(song_id, SongDoc(title=title), status=status))
    return song_id


def test_queue_add_list_move_next_delete(api: TestClient, database_url: str) -> None:
    song = _song(database_url, "Paper Lanterns")
    assert api.get("/api/v1/queue").json()["turns"] == []
    ann = api.post("/api/v1/queue", json={"song_id": song, "singers": ["Ann"]})
    assert ann.status_code == 201
    assert ann.json()["title"] == "Paper Lanterns"
    anyone = api.post("/api/v1/queue", json={"song_id": song}).json()
    assert anyone["singers"] == []

    view = api.get("/api/v1/queue").json()
    assert [t["singers"] for t in view["turns"]] == [["Ann"], []]
    assert view["version"] >= 2

    assert api.post(f"/api/v1/queue/{anyone['entry_id']}/move", json={"by": -1}).status_code == 204
    assert [t["singers"] for t in api.get("/api/v1/queue").json()["turns"]] == [[], ["Ann"]]
    assert api.post(f"/api/v1/queue/{anyone['entry_id']}/move", json={"by": 2}).status_code == 422

    started = api.post("/api/v1/queue/next").json()["turn"]
    assert (started["singers"], started["status"]) == ([], "singing")
    assert api.delete(f"/api/v1/queue/{ann.json()['entry_id']}").status_code == 204
    assert api.delete(f"/api/v1/queue/{ann.json()['entry_id']}").status_code == 404
    assert api.delete("/api/v1/queue/not-a-uuid").status_code == 404
    assert api.post("/api/v1/queue/next").json() == {"turn": None}


@contextlib.contextmanager
def browser(api: TestClient, jar: dict[str, str]) -> Iterator[TestClient]:
    """Another guest's browser: the one test client (the app's connections live on its loop) with that browser's
    cookies for the duration; what the server sets goes back into ``jar``."""
    own = dict(api.cookies)
    api.cookies.clear()
    api.cookies.update(jar)
    try:
        yield api
    finally:
        jar.clear()
        jar.update(dict(api.cookies))
        api.cookies.clear()
        api.cookies.update(own)


def test_a_guest_moves_and_removes_only_the_turns_they_queued(api: TestClient, database_url: str) -> None:
    song = _song(database_url, "Paper Lanterns")
    ann = api.post("/api/v1/queue", json={"song_id": song, "singers": ["Ann"]}).json()["entry_id"]
    bobs: dict[str, str] = {}
    with browser(api, bobs) as bob_browser:
        bob = bob_browser.post("/api/v1/queue", json={"song_id": song, "singers": ["Bob"]}).json()["entry_id"]
        assert bob_browser.post(f"/api/v1/queue/{ann}/move", json={"by": 1}).status_code == 403
        assert bob_browser.delete(f"/api/v1/queue/{ann}").status_code == 403
    with browser(api, {}) as fresh:  # a browser that queued nothing
        assert fresh.delete(f"/api/v1/queue/{ann}").status_code == 403
    assert [t["singers"] for t in api.get("/api/v1/queue").json()["turns"]] == [["Ann"], ["Bob"]]

    with browser(api, bobs) as bob_browser:
        assert bob_browser.post(f"/api/v1/queue/{bob}/move", json={"by": -1}).status_code == 204
        assert bob_browser.delete(f"/api/v1/queue/{bob}").status_code == 204
    assert api.delete(f"/api/v1/queue/{ann}").status_code == 204


def test_each_turn_says_whether_it_is_this_browsers(api: TestClient, database_url: str) -> None:
    song = _song(database_url, "Paper Lanterns")
    api.post("/api/v1/queue", json={"song_id": song, "singers": ["Ann"]})
    bobs: dict[str, str] = {}
    with browser(api, bobs) as bob_browser:
        bob_browser.post("/api/v1/queue", json={"song_id": song, "singers": ["Bob"]})
        assert [t.get("mine") for t in bob_browser.get("/api/v1/queue").json()["turns"]] == [False, True]
    assert [t.get("mine") for t in api.get("/api/v1/queue").json()["turns"]] == [True, False]


def test_unknown_and_unfinished_songs(api: TestClient, database_url: str) -> None:
    assert api.post("/api/v1/queue", json={"song_id": str(uuid.uuid4())}).status_code == 404
    busy = _song(database_url, "Still Separating", status="processing")
    assert api.post("/api/v1/queue", json={"song_id": busy}).status_code == 409
    assert api.post("/api/v1/queue", json={"song_id": "../etc"}).status_code == 422


def test_without_the_database_the_queue_is_unavailable(client: TestClient) -> None:
    assert client.get("/api/v1/queue").status_code == 503
    assert client.post("/api/v1/queue/next").status_code == 503


@pytest.mark.asyncio
async def test_event_stream_sends_the_version_then_each_change(parts: tuple[SingingQueue, Catalog]) -> None:
    queue, catalog = parts
    song = str(uuid.uuid4())
    await catalog.add(song, SongDoc(title="Paper Lanterns"), status="completed")
    open_for = iter([False, False, True])
    events = queue_events(queue, lambda: asyncio.sleep(0, next(open_for)), keepalive=0.05)
    assert await anext(events) == f"event: queue\ndata: {queue.version}\n\n"
    assert await anext(events) == ": keepalive\n\n"
    await queue.add(song, ["Ann"])
    assert await anext(events) == f"event: queue\ndata: {queue.version}\n\n"
    with pytest.raises(StopAsyncIteration):
        await anext(events)
