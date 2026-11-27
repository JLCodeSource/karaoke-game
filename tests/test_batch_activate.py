"""The batch runner leaves each song on the option the user wants active (scripts/batch_runner.py).

Every reprocess makes the option just made the active one, so without this the last option made would stay active.
Activating re-queues the notes, so it is the last thing done for a song.
"""

from pathlib import Path

from tests.batch_support import listed, make_runner, ref_of
from tests.fake_karaoke_api import FakeKaraokeApi, FakeSong


def test_a_new_song_is_made_active_on_high_after_its_options_are_done(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    make_runner(fake, tmp_path, options=("high", "fast")).run([listed(tmp_path)])  # fast is made last
    assert fake.calls[-1] == ("activate", "Open Strings", "high")
    assert fake.songs["id-1"].active == "high"


def test_a_song_goes_back_to_the_option_that_was_active_before_the_batch(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    fake.songs["id-9"] = FakeSong("id-9", "Open Strings", ref_of(song), status="completed", stems=["fast"], active="fast")
    make_runner(fake, tmp_path, options=("high",)).run([song])
    assert fake.calls == [("reprocess", "Open Strings", "high"), ("activate", "Open Strings", "fast")]
    assert fake.songs["id-9"].active == "fast"


def test_activation_waits_until_every_option_is_done(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    make_runner(fake, tmp_path, options=("high", "fast")).run([listed(tmp_path), listed(tmp_path, "Second")])
    kinds = [(call[0], call[1]) for call in fake.calls]
    assert kinds == [
        ("ingest", "Open Strings"),
        ("reprocess", "Open Strings"),
        ("activate", "Open Strings"),
        ("ingest", "Second"),
        ("reprocess", "Second"),
        ("activate", "Second"),
    ]


def test_a_song_already_on_the_wanted_option_is_not_activated_again(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    make_runner(fake, tmp_path, options=("fast", "high")).run([listed(tmp_path)])  # high is made last, and is wanted
    assert [call[0] for call in fake.calls] == ["ingest", "reprocess"]


def test_a_wanted_option_the_song_has_no_stems_for_is_left_alone(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    make_runner(fake, tmp_path, options=("fast",)).run([listed(tmp_path)])  # high is the default, never made
    assert [call[0] for call in fake.calls] == ["ingest"]
    assert fake.songs["id-1"].active == "fast"


def test_a_finished_song_is_not_activated_again_by_a_later_run(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    make_runner(fake, tmp_path, options=("high", "fast")).run([song])
    assert fake.calls[-1] == ("activate", "Open Strings", "high")
    fake.songs["id-1"].active = "fast"  # someone changes it afterwards; the batch must not undo that
    calls = list(fake.calls)
    make_runner(fake, tmp_path, options=("high", "fast")).run([song])
    assert fake.calls == calls
