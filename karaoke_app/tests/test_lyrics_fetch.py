"""Fetching lyrics for a song that has none: from a fake LRCLIB, into the store and the catalog (invented words)."""

import uuid

import httpx
import pytest
import pytest_asyncio
from fakes import FakeCatalog, FakeStorage
from helpers import add_song
from test_lrclib_words import record
from test_lyric_align import SUNG, voice
from test_lyric_alignment_api import wav_bytes

from catalog import SongDoc
from lyrics_fetch import BackfillSummary, LyricsOutcome, backfill_lyrics, fetch_lyrics
from processing import NotFoundError
from shared.config import VOCALS_BUCKET
from shared.schemas.song_package import LyricItem, SongManifest
from store import SongStore

Lrclib = tuple[httpx.AsyncClient, list[httpx.Request]]


def lrclib(records: list[dict[str, object]], status: int = 200) -> Lrclib:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=records)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle)), seen


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


async def bare(store: SongStore, catalog: FakeCatalog, song_id: str | None = None, title: str = "Test Tune") -> str:
    """A song ingested with no lyrics (the batch's case): in storage and in the catalog, 20 s long."""
    song_id = song_id or str(uuid.uuid4())
    manifest = SongManifest(title=title, artist="Nobody", duration=20.0)
    stored = await store.put_song(song_id, manifest, b"audio", ".wav")
    await catalog.add(uuid.UUID(song_id), SongDoc(title=title, artist="Nobody", duration=20.0))
    assert not stored.has_lyrics
    return song_id


@pytest_asyncio.fixture
async def bare_song(store: SongStore, catalog: FakeCatalog, song_id: str) -> str:
    return await bare(store, catalog, song_id)


@pytest.mark.asyncio
async def test_synced_lyrics_are_stored_and_the_song_now_has_lyrics(
    store: SongStore, catalog: FakeCatalog, bare_song: str
) -> None:
    client, seen = lrclib([record(word_sync=False)])
    outcome = await fetch_lyrics(store, catalog, client, bare_song)
    assert (outcome.status, outcome.lines) == ("found", 2)
    assert [(i.text, i.start) for i in await store.get_lyrics(bare_song)] == [("la la la", 2.0), ("hey ho", 6.0)]
    stored = await store.get_song(bare_song)
    assert stored is not None
    assert stored.has_lyrics
    row = await catalog.get(bare_song)
    assert row is not None
    assert row.doc.has_lyrics
    assert dict(seen[0].url.params)["track_name"] == "Test Tune"


@pytest.mark.asyncio
async def test_word_timing_is_kept_when_lrclib_has_it(store: SongStore, catalog: FakeCatalog, bare_song: str) -> None:
    outcome = await fetch_lyrics(store, catalog, lrclib([record()])[0], bare_song)
    assert (outcome.lines, outcome.words) == (2, 5)
    words = await store.get_word_lyrics(bare_song)
    assert words is not None
    assert [w.text for w in words.word_items()] == ["la", "la", "la", "hey", "ho"]


@pytest.mark.asyncio
async def test_a_song_with_a_vocal_stem_is_aligned_at_once(
    store: SongStore, storage: FakeStorage, catalog: FakeCatalog, bare_song: str
) -> None:
    await storage.put_bytes(VOCALS_BUCKET, f"{bare_song}_high_vocals.mp3", wav_bytes(voice(SUNG)))
    outcome = await fetch_lyrics(store, catalog, lrclib([record()])[0], bare_song)
    assert outcome.aligned
    assert await store.get_aligned_lyrics(bare_song) is not None


@pytest.mark.asyncio
async def test_without_a_vocal_stem_yet_nothing_is_aligned(store: SongStore, catalog: FakeCatalog, bare_song: str) -> None:
    outcome = await fetch_lyrics(store, catalog, lrclib([record()])[0], bare_song)
    assert not outcome.aligned
    assert await store.get_aligned_lyrics(bare_song) is None


@pytest.mark.asyncio
async def test_a_manifest_without_a_length_uses_the_catalog_rows_length(store: SongStore, catalog: FakeCatalog) -> None:
    song_id = str(uuid.uuid4())
    await store.put_song(song_id, SongManifest(title="Test Tune", artist="Nobody"), b"audio", ".wav")
    await catalog.add(uuid.UUID(song_id), SongDoc(title="Test Tune", artist="Nobody", duration=20.0))
    wrong_length, right_length = record(duration=300.0, rid=1), record(duration=20.0, rid=2)
    outcome = await fetch_lyrics(store, catalog, lrclib([wrong_length, right_length])[0], song_id)
    assert outcome.status == "found"
    other = await fetch_lyrics(store, catalog, lrclib([wrong_length])[0], await bare_without_length(store, catalog))
    assert other.status == "not_found"


async def bare_without_length(store: SongStore, catalog: FakeCatalog) -> str:
    song_id = str(uuid.uuid4())
    await store.put_song(song_id, SongManifest(title="Test Tune", artist="Nobody"), b"audio", ".wav")
    await catalog.add(uuid.UUID(song_id), SongDoc(title="Test Tune", artist="Nobody", duration=20.0))
    return song_id


@pytest.mark.asyncio
async def test_no_match_leaves_the_song_as_it_was_and_says_why(store: SongStore, catalog: FakeCatalog, bare_song: str) -> None:
    outcome = await fetch_lyrics(store, catalog, lrclib([record(duration=300.0)])[0], bare_song)
    assert outcome.status == "not_found"
    assert await store.get_lyrics(bare_song) == []
    row = await catalog.get(bare_song)
    assert row is not None
    assert not row.doc.has_lyrics
    lookup = row.doc.model_extra["lyrics_lookup"] if row.doc.model_extra else {}
    assert lookup["status"] == "not_found"
    assert "length" in lookup["reason"]


@pytest.mark.asyncio
async def test_an_lrclib_error_is_a_no_match_not_a_crash(store: SongStore, catalog: FakeCatalog, bare_song: str) -> None:
    outcome = await fetch_lyrics(store, catalog, lrclib([], status=500)[0], bare_song)
    assert outcome.status == "not_found"


@pytest.mark.asyncio
async def test_only_plain_lyrics_are_recorded_as_such_and_not_stored_as_timed(
    store: SongStore, catalog: FakeCatalog, bare_song: str
) -> None:
    plain_only = {**record(word_sync=False), "syncedLyrics": None}
    outcome = await fetch_lyrics(store, catalog, lrclib([plain_only])[0], bare_song)
    assert outcome.status == "plain_only"
    assert await store.get_lyrics(bare_song) == []


@pytest.mark.asyncio
async def test_a_song_that_has_lyrics_is_not_looked_up(store: SongStore, catalog: FakeCatalog, song_id: str) -> None:
    await add_song(store, song_id, lyrics=[LyricItem(text="mine", start=0, duration=1)])
    client, seen = lrclib([record()])
    outcome = await fetch_lyrics(store, catalog, client, song_id)
    assert (outcome.status, seen) == ("already_has", [])


@pytest.mark.asyncio
async def test_a_second_run_changes_nothing(store: SongStore, catalog: FakeCatalog, bare_song: str) -> None:
    client, seen = lrclib([record(word_sync=False)])
    await fetch_lyrics(store, catalog, client, bare_song)
    again = await fetch_lyrics(store, catalog, client, bare_song)
    assert (again.status, len(seen)) == ("already_has", 1)


@pytest.mark.asyncio
async def test_it_works_without_a_catalog(store: SongStore, bare_song: str) -> None:
    outcome = await fetch_lyrics(store, None, lrclib([record(word_sync=False)])[0], bare_song)
    assert outcome.status == "found"


@pytest.mark.asyncio
async def test_an_unknown_song_is_not_found(store: SongStore, catalog: FakeCatalog) -> None:
    with pytest.raises(NotFoundError):
        await fetch_lyrics(store, catalog, lrclib([])[0], str(uuid.uuid4()))


@pytest.mark.asyncio
@pytest.mark.usefixtures("bare_song")
async def test_the_backfill_counts_a_song_missing_from_storage_and_carries_on(store: SongStore, catalog: FakeCatalog) -> None:
    await catalog.add(uuid.uuid4(), SongDoc(title="Ghost", duration=20.0))  # in the catalog, never stored
    summary = await backfill_lyrics(store, catalog, lrclib([record(word_sync=False)])[0], interval=0)
    assert (summary.found, summary.failed) == (1, 1)


@pytest.mark.asyncio
@pytest.mark.usefixtures("bare_song")
async def test_the_backfill_survives_one_song_blowing_up(
    store: SongStore, catalog: FakeCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_: object) -> LyricsOutcome:
        raise RuntimeError

    monkeypatch.setattr("lyrics_fetch.fetch_lyrics", boom)
    summary = await backfill_lyrics(store, catalog, lrclib([])[0], interval=0)
    assert summary.failed == 1


@pytest.mark.asyncio
@pytest.mark.usefixtures("bare_song")
async def test_the_backfill_reports_its_progress_as_it_goes(store: SongStore, catalog: FakeCatalog) -> None:
    await bare(store, catalog, title="Other Tune")
    reports: list[tuple[int, int, int]] = []

    def report(summary: BackfillSummary, processed: int, total: int) -> None:
        reports.append((processed, total, summary.found))

    client = lrclib([record(word_sync=False)])[0]
    summary = await backfill_lyrics(store, catalog, client, interval=0, on_progress=report)
    assert reports == [(0, 2, 0), (1, 2, 1), (2, 2, 2)]  # the total up front, then after each song
    assert summary.found == 2
