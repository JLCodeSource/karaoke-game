"""The cover backfill: a cover from the music folder (by audio hash) or the internet, stored with the song, safe to repeat."""

import hashlib
import logging
import uuid
from pathlib import Path

import httpx
import pytest
from audio_fixtures import synth_wav
from fakes import FakeCatalog
from music_files import PNG, make_wav

from catalog import CatalogStore, SongDoc, StoredFile
from cover_backfill import CoverSummary, backfill_covers
from music_scan import MusicScanner
from shared.schemas.song_package import SongManifest
from store import SongStore

pytestmark = pytest.mark.asyncio

BROKEN = "the fake internet broke"
HTML = b"<html>not an image</html>"


class Internet:
    """A fake MusicBrainz and Cover Art Archive that records the hosts asked; the live services are never called."""

    def __init__(self, *, cover: bytes | None = PNG, length: float = 20.0, boom: bool = False) -> None:
        self.hosts: list[str] = []
        self.cover, self.length, self.boom = cover, length, boom
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.hosts.append(request.url.host)
        if self.boom:
            raise RuntimeError(BROKEN)
        if request.url.host == "musicbrainz.org":
            release = {"id": "rel-1", "title": "Invented Album"}
            return httpx.Response(
                200, json={"recordings": [{"score": 100, "length": self.length * 1000, "releases": [release]}]}
            )
        if self.cover is None:
            return httpx.Response(404)
        return httpx.Response(200, content=self.cover, headers={"content-type": "image/png"})


async def add(
    store: SongStore,
    catalog: CatalogStore,
    audio: bytes,
    title: str,
    *,
    artist: str | None = "Night Choir",
    ref: str | None = None,
    has_cover: bool = False,
) -> str:
    """A song as the batch uploader leaves it: stored and in the catalog, with its audio's hash, and no cover."""
    song_id = str(uuid.uuid4())
    await store.put_song(song_id, SongManifest(title=title, artist=artist, duration=20.0), audio, ".wav")
    files = {"source": StoredFile(key=f"{song_id}.wav", sha256=hashlib.sha256(audio).hexdigest(), size=len(audio))}
    doc = SongDoc(title=title, artist=artist, duration=20.0, files=files, has_cover=has_cover)
    await catalog.add(song_id, doc, source_ref=ref)
    return song_id


async def has_cover(store: SongStore, catalog: FakeCatalog, song_id: str) -> bool:
    row = await catalog.get(song_id)
    assert row is not None
    return row.doc.has_cover and await store.get_cover(song_id) == (PNG, "image/png")


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


@pytest.fixture
def folder(tmp_path: Path) -> MusicScanner:
    return MusicScanner(tmp_path)


async def test_a_song_gets_the_cover_of_the_folder_file_with_the_same_audio(
    store: SongStore, catalog: FakeCatalog, folder: MusicScanner, tmp_path: Path
) -> None:
    file = make_wav(tmp_path / "Night Choir" / "orbit.wav", title="Quiet Orbit", art=PNG, sound=synth_wav(0.3))
    song = await add(store, catalog, file.read_bytes(), "Quiet Orbit")
    internet = Internet()
    summary = await backfill_covers(store, catalog, internet.client, folder, interval=0)
    assert (summary.from_folder, summary.found_online, summary.failed) == (1, 0, 0)
    assert summary.results[0].outcome == "from_folder"
    assert await has_cover(store, catalog, song)
    assert internet.hosts == []  # the folder had it: nothing was asked online


async def test_a_song_made_from_another_file_matches_by_its_source_ref(
    store: SongStore, catalog: FakeCatalog, folder: MusicScanner, tmp_path: Path
) -> None:
    """The batch uploads a flac copy of a file it converted; its source_ref is the hash of the original."""
    original = make_wav(tmp_path / "glass.wav", title="Glass Harbour", art=PNG, sound=synth_wav(0.4))
    ref = "file:" + hashlib.sha256(original.read_bytes()).hexdigest()
    song = await add(store, catalog, b"converted copy", "Glass Harbour", ref=ref)
    summary = await backfill_covers(store, catalog, None, folder, interval=0)
    assert summary.from_folder == 1
    assert await has_cover(store, catalog, song)


async def test_without_a_folder_file_the_cover_comes_from_the_internet(store: SongStore, catalog: FakeCatalog) -> None:
    song = await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    internet = Internet()
    summary = await backfill_covers(store, catalog, internet.client, None, interval=0)
    assert (summary.found_online, summary.from_folder) == (1, 0)
    assert internet.hosts == ["musicbrainz.org", "coverartarchive.org"]
    assert await has_cover(store, catalog, song)


async def test_a_song_nobody_has_a_cover_for_is_not_found_and_tried_again_next_time(
    store: SongStore, catalog: FakeCatalog, folder: MusicScanner
) -> None:
    song = await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    first = await backfill_covers(store, catalog, Internet(cover=None).client, folder, interval=0)
    assert (first.not_found, first.results[0].outcome) == (1, "not_found")
    assert not await has_cover(store, catalog, song)
    second = await backfill_covers(store, catalog, Internet().client, folder, interval=0)
    assert second.found_online == 1
    assert await has_cover(store, catalog, song)


async def test_a_second_run_leaves_songs_with_a_cover_alone(store: SongStore, catalog: FakeCatalog) -> None:
    await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    await backfill_covers(store, catalog, Internet().client, None, interval=0)
    internet = Internet()
    again = await backfill_covers(store, catalog, internet.client, None, interval=0)
    assert (again.skipped, again.found_online, again.results[0].outcome) == (1, 0, "skipped")
    assert internet.hosts == []


async def test_without_an_internet_client_nothing_is_asked_online(store: SongStore, catalog: FakeCatalog) -> None:
    await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    summary = await backfill_covers(store, catalog, None, None, interval=0)
    assert (summary.not_found, summary.results[0].reason) == (1, "online lookups are off")


async def test_a_song_without_an_artist_cannot_be_looked_up(store: SongStore, catalog: FakeCatalog) -> None:
    await add(store, catalog, synth_wav(0.2), "Quiet Orbit", artist=None)
    internet = Internet()
    summary = await backfill_covers(store, catalog, internet.client, None, interval=0)
    assert (summary.not_found, summary.results[0].reason) == (1, "no artist to look up")
    assert internet.hosts == []


async def test_an_answer_that_is_not_an_image_is_not_stored(store: SongStore, catalog: FakeCatalog) -> None:
    song = await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    summary = await backfill_covers(store, catalog, Internet(cover=HTML).client, None, interval=0)
    assert (summary.not_found, summary.results[0].reason) == (1, "the answer was not an image")
    assert await store.get_cover(song) is None


async def test_one_song_failing_is_reported_and_the_rest_carry_on(
    store: SongStore, catalog: FakeCatalog, logged: list[logging.LogRecord]
) -> None:
    await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    summary = await backfill_covers(store, catalog, Internet(boom=True).client, None, interval=0)
    assert summary.failed == 1
    assert summary.results[0].outcome == "failed"
    assert summary.results[0].reason == "The cover could not be fetched; the server log says why"
    assert BROKEN not in str(summary.results[0])
    assert any(BROKEN in (r.exc_text or "") or r.exc_info for r in logged)


async def test_progress_is_reported_up_front_and_after_each_song(store: SongStore, catalog: FakeCatalog) -> None:
    await add(store, catalog, synth_wav(0.2), "Quiet Orbit")
    await add(store, catalog, synth_wav(0.3), "Glass Harbour", has_cover=True)
    reports: list[tuple[int, int, int]] = []

    def report(summary: CoverSummary, done: int, total: int) -> None:
        reports.append((done, total, summary.found_online + summary.skipped))

    await backfill_covers(store, catalog, Internet().client, None, interval=0, on_progress=report)
    assert reports == [(0, 2, 0), (1, 2, 1), (2, 2, 2)]
