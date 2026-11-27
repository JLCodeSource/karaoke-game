"""Characterisation: the queue routes' refusals and event stream, and the queue's impossible-state guard."""

import asyncio
import importlib
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from catalog import Catalog, Song, SongDoc
from db import make_engine, make_sessions
from queue_routes import queue_event_stream
from singing_queue import SingingQueue


@pytest_asyncio.fixture
async def parts(database_url: str) -> AsyncIterator[tuple[SingingQueue, Catalog]]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE songs CASCADE"))
    sessions = make_sessions(engine)
    yield SingingQueue(sessions), Catalog(sessions)
    await engine.dispose()


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs CASCADE"))
        await engine.dispose()

    asyncio.run(wipe())
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(importlib.import_module("main").app) as client:
        yield client


def test_moving_or_removing_a_turn_that_is_not_waiting_is_not_found(api: TestClient) -> None:
    moved = api.post(f"/api/v1/queue/{uuid.uuid4()}/move", json={"by": 1})
    assert (moved.status_code, moved.json()["detail"]) == (404, "No such waiting turn")
    for entry_id in ("not-a-uuid", str(uuid.uuid4())):
        removed = api.delete(f"/api/v1/queue/{entry_id}")
        assert (removed.status_code, removed.json()["detail"]) == (404, "No such turn")


class _Request:
    async def is_disconnected(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_the_event_stream_route_streams_server_sent_events(parts: tuple[SingingQueue, Catalog]) -> None:
    queue, _ = parts
    response = await queue_event_stream(_Request(), queue)  # type: ignore[arg-type]  # only is_disconnected is read
    assert response.media_type == "text/event-stream"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    chunks = [chunk async for chunk in response.body_iterator]
    assert chunks == [f"event: queue\ndata: {queue.version}\n\n"], "a client already gone gets only the version"


@pytest.mark.asyncio
async def test_a_waiting_turn_whose_song_vanished_is_an_error(
    parts: tuple[SingingQueue, Catalog], monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, catalog = parts
    song = str(uuid.uuid4())
    await catalog.add(song, SongDoc(title="Paper Lanterns"), status="completed")
    await queue.add(song, ["Ann"])
    real_get = AsyncSession.get

    async def get(self: AsyncSession, entity: type, ident: object, **kw: object) -> object:
        return None if entity is Song else await real_get(self, entity, ident, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(AsyncSession, "get", get)
    with pytest.raises(RuntimeError, match="has no song"):
        await queue.next()
