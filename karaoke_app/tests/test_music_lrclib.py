"""LRCLIB lookups for indexed files that no sidecar or tag already times (real Postgres, a fake LRCLIB)."""

import logging
from collections.abc import AsyncIterator, Collection
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from music_files import make_flac, make_wav
from sqlalchemy import text

from db import make_engine, make_sessions
from lookups import RateLimiter
from music_index import scan_folder
from music_library import IndexedFile, MusicLibrary
from music_lrclib import MAX_CONSECUTIVE_FAILURES, LookupCounts, look_up_lyrics

TIMED = "[00:00.50]paper\n[00:01.50]lanterns"


class FakeLrclib:
    """LRCLIB with timed lyrics for Paper Lanterns, only untimed ones for Glass Harbour, and nothing else."""

    def __init__(self, *, down: Collection[str] = (), outage: bool = False) -> None:
        """``down``: the titles whose request fails with a 500; ``outage``: every request does."""
        self.asked: list[str] = []
        self.down, self.outage = down, outage
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        title = request.url.params["track_name"]
        self.asked.append(title)
        if self.outage or title in self.down:
            return httpx.Response(500)
        record = {"trackName": title, "artistName": "x", "duration": 2.0}
        if title == "Paper Lanterns":
            return httpx.Response(200, json=[{**record, "syncedLyrics": TIMED, "plainLyrics": "paper\nlanterns"}])
        if title == "Glass Harbour":
            return httpx.Response(200, json=[{**record, "plainLyrics": "slow words"}])
        return httpx.Response(200, json=[])


class CountingLimiter(RateLimiter):
    def __init__(self) -> None:
        super().__init__(0)
        self.waits = 0

    async def wait(self) -> None:
        self.waits += 1


@pytest_asyncio.fixture
async def library(database_url: str) -> AsyncIterator[MusicLibrary]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE music_folders CASCADE"))
    yield MusicLibrary(make_sessions(engine))
    await engine.dispose()


@pytest_asyncio.fixture
async def indexed(library: MusicLibrary, tmp_path: Path) -> MusicLibrary:
    root = tmp_path / "music"
    make_wav(root / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", seconds=2.0)
    make_flac(root / "orbit.flac", title="Quiet Orbit", artist="Night Choir", seconds=2.0, lyrics="[00:01.00]round")
    make_wav(root / "harbour.wav", title="Glass Harbour", plain_lyrics="slow words", seconds=2.0)
    make_wav(root / "echo.wav", title="Lost Echo", seconds=2.0)
    (root / "echo.txt").write_text("#TITLE:Lost Echo\n#BPM:120\n: 0 4 0 Ec\n: 4 4 2 ho\nE\n")
    await scan_folder(library, root, await library.add_folder(".", "All", "tester"))
    return library


async def by_title(library: MusicLibrary) -> dict[str, IndexedFile]:
    return {f.title: f for f in (await library.search()).files}


def assert_no_song_details(caplog: pytest.LogCaptureFixture) -> None:
    for secret in ("lanterns", "Lanterns", "harbour", "Harbour", "Invented", "wav"):
        assert secret not in caplog.text


@pytest.mark.asyncio
async def test_a_file_with_no_timed_lyrics_gets_them_from_lrclib(indexed: MusicLibrary) -> None:
    internet = FakeLrclib()
    counts = await look_up_lyrics(indexed, internet.client, RateLimiter(0))
    lanterns = (await by_title(indexed))["Paper Lanterns"]
    assert (lanterns.lyrics_found, lanterns.lyrics_kind, lanterns.lyrics_source) == (True, "synced", "lrclib")
    assert (lanterns.has_word_timing, lanterns.has_pitch) == (False, False)
    assert counts == LookupCounts(checked=2, found=1, remaining=0)


@pytest.mark.asyncio
async def test_only_files_without_timed_lyrics_are_asked_about(indexed: MusicLibrary) -> None:
    internet = FakeLrclib()
    await look_up_lyrics(indexed, internet.client, RateLimiter(0))
    assert sorted(internet.asked) == ["Glass Harbour", "Paper Lanterns"], "a sidecar or embedded timing comes first"
    files = await by_title(indexed)
    assert files["Lost Echo"].lyrics_source == "ultrastar file"
    assert files["Quiet Orbit"].lyrics_source == "embedded"


@pytest.mark.asyncio
async def test_untimed_lyrics_from_lrclib_do_not_replace_a_files_own(indexed: MusicLibrary) -> None:
    await look_up_lyrics(indexed, FakeLrclib().client, RateLimiter(0))
    harbour = (await by_title(indexed))["Glass Harbour"]
    assert (harbour.lyrics_kind, harbour.lyrics_source) == ("plain", "embedded")


@pytest.mark.asyncio
async def test_an_answer_is_remembered_so_a_file_is_asked_once(indexed: MusicLibrary) -> None:
    internet = FakeLrclib()
    await look_up_lyrics(indexed, internet.client, RateLimiter(0))
    again = await look_up_lyrics(indexed, internet.client, RateLimiter(0))
    assert again == LookupCounts(checked=0, found=0, remaining=0)
    assert len(internet.asked) == 2, "found or not, nothing is asked twice"


@pytest.mark.asyncio
async def test_lookups_are_rate_limited_and_capped_per_call(indexed: MusicLibrary) -> None:
    internet, limiter = FakeLrclib(), CountingLimiter()
    first = await look_up_lyrics(indexed, internet.client, limiter, limit=1)
    assert (first.checked, first.remaining, limiter.waits) == (1, 1, 1)
    second = await look_up_lyrics(indexed, internet.client, limiter, limit=1)
    assert (second.checked, second.remaining, limiter.waits) == (1, 0, 2)


@pytest.mark.asyncio
async def test_lookups_log_no_paths_or_song_details(indexed: MusicLibrary, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    await look_up_lyrics(indexed, FakeLrclib().client, RateLimiter(0))
    assert caplog.records, "a lookup says something"
    assert_no_song_details(caplog)


@pytest.mark.asyncio
async def test_a_failed_request_is_not_remembered_as_not_found(indexed: MusicLibrary) -> None:
    outage = FakeLrclib(down={"Paper Lanterns"})
    counts = await look_up_lyrics(indexed, outage.client, RateLimiter(0))
    assert counts == LookupCounts(checked=1, found=0, remaining=1, failed=1), "Glass Harbour was answered, Lanterns was not"
    assert (await by_title(indexed))["Paper Lanterns"].lyrics_found is False

    healthy = FakeLrclib()
    retried = await look_up_lyrics(indexed, healthy.client, RateLimiter(0))
    assert healthy.asked == ["Paper Lanterns"], "only the file that failed is asked again"
    assert retried == LookupCounts(checked=1, found=1, remaining=0, failed=0)


@pytest.mark.asyncio
async def test_a_real_miss_is_still_remembered(indexed: MusicLibrary) -> None:
    await look_up_lyrics(indexed, FakeLrclib(down={"Paper Lanterns"}).client, RateLimiter(0))
    again = FakeLrclib()
    await look_up_lyrics(indexed, again.client, RateLimiter(0))
    assert "Glass Harbour" not in again.asked, "an empty answer is kept for a week even while another file failed"


@pytest.mark.asyncio
async def test_a_run_that_keeps_failing_stops_early(library: MusicLibrary, tmp_path: Path) -> None:
    root = tmp_path / "music"
    for number in range(MAX_CONSECUTIVE_FAILURES + 3):
        make_wav(root / f"track{number}.wav", title=f"Song {number}", seconds=2.0)
    await scan_folder(library, root, await library.add_folder(".", "All", "tester"))
    outage = FakeLrclib(outage=True)
    counts = await look_up_lyrics(library, outage.client, RateLimiter(0))
    assert len(outage.asked) == MAX_CONSECUTIVE_FAILURES, "the rest of the batch is not worked through"
    assert counts == LookupCounts(checked=0, found=0, remaining=MAX_CONSECUTIVE_FAILURES + 3, failed=MAX_CONSECUTIVE_FAILURES)


@pytest.mark.asyncio
async def test_failures_between_answers_do_not_stop_a_run(library: MusicLibrary, tmp_path: Path) -> None:
    root = tmp_path / "music"
    titles = [f"Song {number}" for number in range(MAX_CONSECUTIVE_FAILURES * 2 + 2)]
    for number, title in enumerate(titles):
        make_wav(root / f"track{number}.wav", title=title, seconds=2.0)
    await scan_folder(library, root, await library.add_folder(".", "All", "tester"))
    flaky = FakeLrclib(down={title for number, title in enumerate(titles) if number % 2 == 0})
    counts = await look_up_lyrics(library, flaky.client, RateLimiter(0))
    assert len(flaky.asked) == len(titles), "failures that are not in a row do not end the run"
    assert counts.failed == len(titles) // 2


@pytest.mark.asyncio
async def test_failures_log_only_counts(indexed: MusicLibrary, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    await look_up_lyrics(indexed, FakeLrclib(outage=True).client, RateLimiter(0))
    assert "failed" in caplog.text
    assert_no_song_details(caplog)
