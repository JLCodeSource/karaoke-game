"""The batch runner (scripts/batch_runner.py) against a fake of the game's API (tests/fake_karaoke_api.py)."""

import hashlib
from pathlib import Path

import httpx
import pytest

from scripts.batch_runner import Api, ListedSong, Runner, StateFile
from shared.utils.synth_clip import render_clip, write_wav
from tests.fake_karaoke_api import API_KEY, FakeKaraokeApi, FakeSong

OPTIONS = ("fast", "high")


class Clock:
    """Wall-clock time that only moves when the runner sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_api(fake: FakeKaraokeApi) -> Api:
    return Api(httpx.Client(base_url="http://fake", transport=fake.transport(), headers={"X-API-Key": API_KEY}))


def make_runner(fake: FakeKaraokeApi, tmp_path: Path, clock: Clock | None = None, timeout: float = 600) -> Runner:
    clock = clock or Clock()
    return Runner(
        make_api(fake),
        StateFile(tmp_path / "state.json"),
        OPTIONS,
        timeout=timeout,
        poll=10,
        clock=clock.time,
        sleep=clock.sleep,
    )


def listed(tmp_path: Path, title: str = "Open Strings", artist: str = "Test Ensemble") -> ListedSong:
    pitches = tuple(40 + sum(map(ord, title)) % 20 + step for step in range(3))  # each title gets its own clip
    audio = write_wav(tmp_path / f"{title}.wav", render_clip(pitches))
    return ListedSong(name=f"{artist} - {title}", title=title, artist=artist, path=str(audio))


def ref_of(song: ListedSong) -> str:
    return "file:" + hashlib.sha256(Path(song.path).read_bytes()).hexdigest()


def test_a_new_song_is_ingested_with_the_first_option_then_reprocessed_with_each_other_one(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    runner = make_runner(fake, tmp_path)
    song = listed(tmp_path)
    runner.run([song])
    assert fake.calls == [("ingest", "Open Strings", "fast"), ("reprocess", "Open Strings", "high")]
    stored = StateFile(tmp_path / "state.json").load()[song.name]
    assert {name: o.state for name, o in stored.options.items()} == {"fast": "done", "high": "done"}
    assert stored.song_id == "id-1"
    assert stored.ref == ref_of(song)
    assert fake.songs["id-1"].stems == ["fast", "high"]


def test_a_song_already_in_the_catalog_is_not_ingested_again_and_options_it_has_are_not_redone(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    fake.songs["id-9"] = FakeSong("id-9", "Open Strings", ref_of(song), status="completed", stems=["high"], active="high")
    make_runner(fake, tmp_path).run([song])
    assert fake.calls == [("reprocess", "Open Strings", "fast")]
    assert fake.songs["id-9"].stems == ["high", "fast"]


def test_songs_are_processed_one_after_another(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    first, second = listed(tmp_path, "First"), listed(tmp_path, "Second")
    make_runner(fake, tmp_path).run([first, second])
    assert [call[1:] for call in fake.calls] == [
        ("First", "fast"),
        ("First", "high"),
        ("Second", "fast"),
        ("Second", "high"),
    ]


@pytest.mark.parametrize("limit", [1, 2])
def test_a_limit_stops_the_run_after_that_many_songs(tmp_path: Path, limit: int) -> None:
    fake = FakeKaraokeApi()
    songs = [listed(tmp_path, title) for title in ("A", "B", "C")]
    make_runner(fake, tmp_path).run(songs, limit=limit)
    assert len(fake.songs) == limit
