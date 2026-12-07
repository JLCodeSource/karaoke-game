"""The shared singing queue against a real Postgres (skipped without TEST_DATABASE_URL)."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text

from catalog import Catalog, SongDoc, SongStatus
from db import make_engine, make_sessions
from singing_queue import NotYourTurnError, SingingQueue, SongNotReadyError, UnknownSongError

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def queue(database_url: str) -> AsyncIterator[tuple[SingingQueue, Catalog]]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE songs CASCADE"))
    sessions = make_sessions(engine)
    yield SingingQueue(sessions), Catalog(sessions)
    await engine.dispose()


async def _song(catalog: Catalog, title: str, status: SongStatus = "completed") -> str:
    song_id = str(uuid.uuid4())
    await catalog.add(song_id, SongDoc(title=title, artist="The Invented"), status=status)
    return song_id


async def test_turns_are_queued_in_order_with_their_singers(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    lanterns = await _song(catalog, "Paper Lanterns")
    orbit = await _song(catalog, "Quiet Orbit")
    await q.add(lanterns, [" Ann ", "Bob"])
    await q.add(orbit, [])
    turns = await q.turns()
    assert [(t.title, t.singers, t.status) for t in turns] == [
        ("Paper Lanterns", ["Ann", "Bob"], "waiting"),
        ("Quiet Orbit", [], "waiting"),
    ]
    assert turns[0].artist == "The Invented"


async def test_only_finished_known_songs_can_be_queued(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    with pytest.raises(UnknownSongError):
        await q.add(str(uuid.uuid4()), ["Ann"])
    busy = await _song(catalog, "Still Separating", status="processing")
    with pytest.raises(SongNotReadyError):
        await q.add(busy, ["Ann"])


async def test_fair_rotation_puts_a_new_singer_before_second_turns(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    await q.add(song, ["Ann"])
    await q.add(song, ["Ann"])
    await q.add(song, ["Bob"], fair=True)
    await q.add(song, ["Cat"])  # not fair: to the end
    assert [t.singers for t in await q.turns()] == [["Ann"], ["Bob"], ["Ann"], ["Cat"]]


async def test_move_remove_and_next(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    a = await q.add(song, ["Ann"])
    b = await q.add(song, ["Bob"])
    c = await q.add(song, ["Cat"])
    assert await q.move(c.entry_id, -1)
    assert [t.singers[0] for t in await q.turns()] == ["Ann", "Cat", "Bob"]
    assert await q.move(a.entry_id, -1), "moving the first one earlier is a no-op, not an error"
    assert not await q.move(str(uuid.uuid4()), 1)

    first = await q.next()
    assert first is not None
    assert (first.singers, first.status) == (["Ann"], "singing")
    turns = await q.turns()
    assert [(t.singers[0], t.status) for t in turns] == [("Ann", "singing"), ("Cat", "waiting"), ("Bob", "waiting")]

    assert await q.remove(b.entry_id)
    assert not await q.remove(b.entry_id)
    second = await q.next()
    assert second is not None
    assert second.singers == ["Cat"]
    assert [t.singers[0] for t in await q.turns()] == ["Cat"], "Ann's turn is done"
    assert await q.next() is None
    assert await q.turns() == []


async def test_deleting_a_song_drops_its_turns(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    await q.add(song, ["Ann"])
    await catalog.delete(song)
    assert await q.turns() == []


async def test_changes_wake_anyone_waiting(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    seen = q.version
    waiter = asyncio.create_task(q.wait_for_change(seen, within=5))
    await asyncio.sleep(0.01)
    await q.add(song, ["Ann"])
    assert await asyncio.wait_for(waiter, 1) == seen + 1
    assert await q.wait_for_change(q.version, within=0.01) == q.version, "times out quietly"


async def test_a_turn_remembers_who_added_it(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    await q.add(song, ["Ann"], added_by="guest:one")
    await q.add(song, ["Bob"])
    assert [t.added_by for t in await q.turns()] == ["guest:one", None]


async def test_a_guest_moves_and_removes_only_the_turns_they_added(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    mine = await q.add(song, ["Ann"], added_by="guest:one")
    theirs = await q.add(song, ["Bob"], added_by="guest:two")
    with pytest.raises(NotYourTurnError):
        await q.move(theirs.entry_id, -1, owner="guest:one")
    with pytest.raises(NotYourTurnError):
        await q.remove(theirs.entry_id, owner="guest:one")
    assert [t.singers for t in await q.turns()] == [["Ann"], ["Bob"]]
    assert await q.move(mine.entry_id, 1, owner="guest:one")
    assert await q.remove(mine.entry_id, owner="guest:one")
    assert [t.singers for t in await q.turns()] == [["Bob"]]


async def test_a_turn_nobody_owns_is_managed_by_hosts_only(queue: tuple[SingingQueue, Catalog]) -> None:
    q, catalog = queue
    song = await _song(catalog, "Paper Lanterns")
    old = await q.add(song, ["Ann"])  # queued before turns had owners
    with pytest.raises(NotYourTurnError):
        await q.remove(old.entry_id, owner="guest:one")
    assert await q.remove(old.entry_id)  # no owner given: a host
