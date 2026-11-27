"""Lyrics that LRCLIB has only as plain text: stored untimed, timed against the vocal stem, shown by the player."""

import uuid

import httpx
import pytest
import pytest_asyncio
from fakes import FakeCatalog, FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish, use_catalog
from test_lrclib_words import record
from test_lyric_align import SUNG, voice
from test_lyric_alignment_api import wav_bytes

from catalog import SongDoc
from lyric_alignment import align_plain
from lyrics_fetch import backfill_lyrics, fetch_lyrics
from shared.config import SEPARATED_EVENTS_TOPIC, VOCALS_BUCKET
from shared.schemas.song_package import SongManifest
from store import SongStore
from tracker import record_event

PLAIN = ["la la la", "hey ho", "fa la la la la", "oh"]  # the lines of SUNG, as LRCLIB's plain lyrics give them
PLAIN_ONLY = {**record(word_sync=False), "syncedLyrics": None, "plainLyrics": "\n".join(PLAIN)}


def lrclib(records: list[dict[str, object]]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=records)))


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


@pytest_asyncio.fixture
async def bare_song(store: SongStore, catalog: FakeCatalog, song_id: str) -> str:
    manifest = SongManifest(title="Test Tune", artist="Nobody", duration=20.0)
    await store.put_song(song_id, manifest, b"audio", ".wav")
    await catalog.add(uuid.UUID(song_id), SongDoc(title="Test Tune", artist="Nobody", duration=20.0))
    return song_id


async def add_vocals(storage: FakeStorage, song_id: str) -> None:
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", wav_bytes(voice(SUNG)))


@pytest.mark.asyncio
async def test_plain_lyrics_are_stored_untimed_and_mark_the_song(store: SongStore, song_id: str) -> None:
    await add_song(store, song_id)
    assert await store.get_plain_lyrics(song_id) == []
    await store.put_plain_lyrics(song_id, PLAIN)
    assert await store.get_plain_lyrics(song_id) == PLAIN
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.has_lyrics
    await store.delete_song(song_id)
    assert await store.get_plain_lyrics(song_id) == []


def test_untimed_lines_are_timed_to_where_the_voice_sings() -> None:
    aligned = align_plain(PLAIN, wav_bytes(voice(SUNG)))
    assert [line.text for line in aligned.lines] == PLAIN
    for line, (_, start, _) in zip(aligned.lines, SUNG, strict=True):
        assert line.start == pytest.approx(start, abs=1.0)
    starts = [line.start for line in aligned.lines]
    assert starts == sorted(starts)
    assert all(line.words for line in aligned.lines)


@pytest.mark.asyncio
async def test_a_plain_only_lookup_keeps_the_lines_and_says_they_are_untimed(
    store: SongStore, catalog: FakeCatalog, bare_song: str
) -> None:
    outcome = await fetch_lyrics(store, catalog, lrclib([PLAIN_ONLY]), bare_song)
    assert (outcome.status, outcome.lines, outcome.aligned) == ("plain_only", 4, False)
    assert await store.get_plain_lyrics(bare_song) == PLAIN
    row = await catalog.get(bare_song)
    assert row is not None
    assert row.doc.has_lyrics
    assert (row.doc.model_extra or {})["lyrics_lookup"]["status"] == "plain_only"


@pytest.mark.asyncio
async def test_a_plain_only_lookup_on_a_song_with_vocals_is_timed_at_once(
    store: SongStore, storage: FakeStorage, catalog: FakeCatalog, bare_song: str
) -> None:
    await add_vocals(storage, bare_song)
    outcome = await fetch_lyrics(store, catalog, lrclib([PLAIN_ONLY]), bare_song)
    assert outcome.aligned
    aligned = await store.get_aligned_lyrics(bare_song)
    assert aligned is not None
    assert [line.text for line in aligned.lines] == PLAIN


@pytest.mark.asyncio
async def test_plain_lyrics_are_timed_when_separation_finishes(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await add_song(store, song_id)
    await store.put_plain_lyrics(song_id, PLAIN)
    await add_vocals(storage, song_id)
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"})
    assert await store.get_aligned_lyrics(song_id) is not None


@pytest.mark.asyncio
async def test_the_player_gets_plain_lines_until_they_are_timed(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id)
    await finish(storage, song_id, melody_notes, vocals=False)
    await store.put_plain_lyrics(song_id, PLAIN)
    body = client.get(f"/songs/{song_id}").json()
    assert (body["lyrics"], body["plain_lyrics"], body["lyrics_aligned"]) == ([], PLAIN, False)
    await add_vocals(storage, song_id)
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"})
    body = client.get(f"/songs/{song_id}").json()
    assert body["lyrics_aligned"]
    assert [item["text"] for item in body["lyrics"]] == PLAIN
    assert body["plain_lyrics"] == []


@pytest.mark.asyncio
async def test_a_song_nothing_was_found_for_says_so_to_the_player(
    client: TestClient,
    store: SongStore,
    storage: FakeStorage,
    catalog: FakeCatalog,
    bare_song: str,
    melody_notes: list[dict[str, float]],
) -> None:
    use_catalog(client, catalog)
    await finish(storage, bare_song, melody_notes)
    await fetch_lyrics(store, catalog, lrclib([]), bare_song)
    body = client.get(f"/songs/{bare_song}").json()
    assert body["lyrics_status"] == "not_found"
    assert "LRCLIB" in body["lyrics_reason"]


@pytest.mark.asyncio
async def test_the_backfill_times_songs_that_have_lyrics_and_vocals_but_no_alignment(
    store: SongStore, storage: FakeStorage, catalog: FakeCatalog, bare_song: str
) -> None:
    await fetch_lyrics(store, catalog, lrclib([PLAIN_ONLY]), bare_song)  # found before the stem existed
    await add_vocals(storage, bare_song)
    first = await backfill_lyrics(store, catalog, lrclib([]), interval=0)
    assert (first.aligned, first.found) == (1, 0)
    assert await store.get_aligned_lyrics(bare_song) is not None
    assert (await backfill_lyrics(store, catalog, lrclib([]), interval=0)).aligned == 0  # nothing left to do
