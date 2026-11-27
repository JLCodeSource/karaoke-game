"""The batch runner (scripts/batch_runner.py) against a fake of the game's API (tests/fake_karaoke_api.py)."""

import hashlib
from pathlib import Path

import httpx
import pytest

from scripts.batch_runner import Api, ListedSong, OptionState, Runner, SongState, StateFile
from shared.utils.synth_clip import render_clip, write_wav
from tests.fake_karaoke_api import API_KEY, FakeKaraokeApi, FakeSong

OPTIONS = ("fast", "high")
CONNECTION_REFUSED = "connection refused"


class Clock:
    """Wall-clock time that only moves when the runner sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps = 0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.sleeps += 1
        assert self.sleeps < 1000, "the runner never gave up waiting"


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


class Crash(BaseException):
    """Stands in for kill -9: not an Exception, so nothing in the runner can catch and tidy up."""


def crash_when_waiting(fake: FakeKaraokeApi, tmp_path: Path, song: ListedSong) -> None:
    """Run until the runner first has to wait for the second option, then drop it on the floor."""
    clock = Clock()

    def sleep(seconds: float) -> None:
        if fake.songs["id-1"].job == "high":
            raise Crash
        clock.sleep(seconds)

    runner = make_runner(fake, tmp_path, clock)
    runner.sleep = sleep
    with pytest.raises(Crash):
        runner.run([song])


def test_a_restart_resumes_the_option_that_was_running_without_queueing_it_again(tmp_path: Path) -> None:
    fake = FakeKaraokeApi(polls_to_finish=3)
    song = listed(tmp_path)
    crash_when_waiting(fake, tmp_path, song)
    assert StateFile(tmp_path / "state.json").load()[song.name].options["high"].state == "running"
    make_runner(fake, tmp_path).run([song])  # a new process: only the state file is left
    assert fake.calls == [("ingest", "Open Strings", "fast"), ("reprocess", "Open Strings", "high")]
    states = StateFile(tmp_path / "state.json").load()[song.name].options
    assert {name: o.state for name, o in states.items()} == {"fast": "done", "high": "done"}


def test_a_restart_does_not_redo_options_that_finished(tmp_path: Path) -> None:
    fake = FakeKaraokeApi(polls_to_finish=3)
    song = listed(tmp_path)
    crash_when_waiting(fake, tmp_path, song)
    fake.calls.clear()
    make_runner(fake, tmp_path).run([song])
    assert fake.calls == []


def test_a_song_stuck_past_the_timeout_is_queued_again_once(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.plan[("Open Strings", "high")] = ["stuck", "complete"]
    song = listed(tmp_path)
    make_runner(fake, tmp_path, timeout=100).run([song])
    assert fake.calls.count(("reprocess", "Open Strings", "high")) == 2
    high = StateFile(tmp_path / "state.json").load()[song.name].options["high"]
    assert (high.state, high.requeues) == ("done", 1)


def test_a_song_stuck_again_after_the_requeue_is_marked_failed_with_the_reason(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.plan[("Open Strings", "high")] = ["stuck"]
    song = listed(tmp_path)
    make_runner(fake, tmp_path, timeout=100).run([song])
    assert fake.calls.count(("reprocess", "Open Strings", "high")) == 2  # the original request and one re-queue
    options = StateFile(tmp_path / "state.json").load()[song.name].options
    assert options["fast"].state == "done"
    assert options["high"].state == "failed"
    assert options["high"].reason == "stuck in processing for over 100s, queued again once and stuck again"


def test_a_failed_option_is_not_tried_again_by_a_later_run(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.plan[("Open Strings", "high")] = ["stuck"]
    song = listed(tmp_path)
    make_runner(fake, tmp_path, timeout=100).run([song])
    calls = list(fake.calls)
    make_runner(fake, tmp_path, timeout=100).run([song])
    assert fake.calls == calls


def load(tmp_path: Path, song: ListedSong) -> dict[str, tuple[str, str | None]]:
    options = StateFile(tmp_path / "state.json").load()[song.name].options
    return {name: (o.state, o.reason) for name, o in options.items()}


def test_an_option_the_server_reports_failed_is_marked_failed_with_its_error_and_not_retried(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.plan[("Open Strings", "high")] = ["fail"]
    song = listed(tmp_path)
    make_runner(fake, tmp_path).run([song])
    assert load(tmp_path, song) == {"fast": ("done", None), "high": ("failed", "separation of high failed")}
    assert fake.calls.count(("reprocess", "Open Strings", "high")) == 1


def test_an_option_that_finishes_without_its_stems_is_queued_again_once_then_failed(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.plan[("Open Strings", "high")] = ["empty"]
    song = listed(tmp_path)
    make_runner(fake, tmp_path).run([song])
    assert load(tmp_path, song)["high"] == (
        "failed",
        "finished without the high stems, queued again once and again without them",
    )
    assert fake.calls.count(("reprocess", "Open Strings", "high")) == 2


def test_a_song_the_server_rejects_fails_all_its_options_and_the_run_goes_on(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.rejected_titles.add("Bad")
    bad, good = listed(tmp_path, "Bad"), listed(tmp_path, "Good")
    assert make_runner(fake, tmp_path).run([bad, good]) == 0
    assert load(tmp_path, bad) == dict.fromkeys(OPTIONS, ("failed", "HTTP 422: invalid manifest"))
    assert load(tmp_path, good) == dict.fromkeys(OPTIONS, ("done", None))


def test_a_missing_audio_file_fails_all_the_songs_options(tmp_path: Path) -> None:
    song = ListedSong(name="Ghost - Gone", title="Gone", artist="Ghost", path=str(tmp_path / "gone.wav"))
    make_runner(FakeKaraokeApi(), tmp_path).run([song])
    assert load(tmp_path, song) == dict.fromkeys(OPTIONS, ("failed", f"audio file missing: {song.path}"))


def test_an_unreachable_server_leaves_the_song_unfinished_for_the_next_run(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.unreachable = True
    song = listed(tmp_path)
    assert make_runner(fake, tmp_path).run([song]) == 1
    assert {state for state, _ in load(tmp_path, song).values()} <= {"pending", "running"}
    fake.unreachable = False
    assert make_runner(fake, tmp_path).run([song]) == 0
    assert load(tmp_path, song) == dict.fromkeys(OPTIONS, ("done", None))
    assert fake.calls.count(("ingest", "Open Strings", "fast")) == 1


def test_a_poll_that_cannot_connect_is_tried_again(tmp_path: Path) -> None:
    fake = FakeKaraokeApi(polls_to_finish=2)
    dropped = {"left": 3}

    def flaky(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/status") and dropped["left"] > 0:
            dropped["left"] -= 1
            raise httpx.ConnectError(CONNECTION_REFUSED)
        return fake.handle(request)

    clock = Clock()
    client = httpx.Client(base_url="http://fake", transport=httpx.MockTransport(flaky), headers={"X-API-Key": API_KEY})
    runner = Runner(
        Api(client), StateFile(tmp_path / "state.json"), OPTIONS, timeout=600, poll=10, clock=clock.time, sleep=clock.sleep
    )
    song = listed(tmp_path)
    assert runner.run([song]) == 0
    assert load(tmp_path, song) == dict.fromkeys(OPTIONS, ("done", None))


def prewritten(tmp_path: Path, song: SongState) -> None:
    StateFile(tmp_path / "state.json").save({song.name: song})


def test_a_song_the_server_no_longer_knows_fails_its_pending_options_with_the_reason(tmp_path: Path) -> None:
    song = listed(tmp_path)
    prewritten(tmp_path, SongState(song.name, song.path, ref=ref_of(song), song_id="gone"))
    make_runner(FakeKaraokeApi(), tmp_path).run([song])
    assert load(tmp_path, song) == dict.fromkeys(OPTIONS, ("failed", "HTTP 404: Song not found"))


def test_a_missing_file_leaves_the_options_that_are_done_alone(tmp_path: Path) -> None:
    song = ListedSong(name="Ghost - Gone", title="Gone", artist="Ghost", path=str(tmp_path / "gone.wav"))
    prewritten(tmp_path, SongState(song.name, song.path, options={"fast": OptionState(state="done")}))
    make_runner(FakeKaraokeApi(), tmp_path).run([song])
    assert load(tmp_path, song) == {"fast": ("done", None), "high": ("failed", f"audio file missing: {song.path}")}
