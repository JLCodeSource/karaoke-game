"""The batch runner's command line: the song list, the API key, the three commands and the audio preparation."""

import json
import re
import subprocess
from pathlib import Path

import httpx
import pytest

from scripts import batch_runner
from scripts.batch_runner import ConfigError, StateFile, main, read_api_key, read_list
from tests.batch_support import listed, ref_of
from tests.fake_karaoke_api import API_KEY, FakeKaraokeApi, FakeSong

HEADER = "artist\ttitle\tmatched_path\tconfidence\n"


def write_list(tmp_path: Path, rows: list[tuple[str, str, str, str]]) -> Path:
    path = tmp_path / "matches.tsv"
    path.write_text(HEADER + "".join("\t".join(row) + "\n" for row in rows))
    return path


def test_the_list_is_a_tab_separated_file_with_artist_title_and_path_columns(tmp_path: Path) -> None:
    path = write_list(tmp_path, [("Test Ensemble", "Open Strings", "/m/open.wav", "high")])
    assert read_list(path) == [
        batch_runner.ListedSong("Test Ensemble - Open Strings", "Open Strings", "Test Ensemble", "/m/open.wav")
    ]


def test_a_confidence_filter_keeps_only_the_rows_with_that_confidence(tmp_path: Path) -> None:
    path = write_list(tmp_path, [("A", "One", "/1.wav", "high"), ("B", "Two", "/2.wav", "low")])
    assert [song.title for song in read_list(path, confidence="high")] == ["One"]


def test_a_list_without_the_needed_columns_is_a_config_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.tsv"
    path.write_text("artist\ttitle\n")
    with pytest.raises(ConfigError, match="matched_path"):
        read_list(path)


def test_the_api_key_comes_from_the_environment_first_then_the_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("OTHER=1\nKARAOKE_API_KEY='from-file'\n")
    assert read_api_key({"KARAOKE_API_KEY": "from-env"}, env_file) == "from-env"
    assert read_api_key({}, env_file) == "from-file"


def test_no_api_key_anywhere_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="KARAOKE_API_KEY"):
        read_api_key({}, tmp_path / "missing.env")


def run_main(tmp_path: Path, fake: FakeKaraokeApi, *args: str) -> int:
    return main(
        [args[0], "--state", str(tmp_path / "state.json"), *args[1:]],
        env={"KARAOKE_API_KEY": API_KEY},
        transport=fake.transport(),
    )


def test_run_processes_the_list_and_exits_zero(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    assert run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast,high", "--poll", "0") == 0
    assert fake.songs["id-1"].stems == ["fast", "high"]


def test_activate_names_the_option_every_song_is_left_on(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    args = ("run", "--list", str(path), "--options", "high,fast", "--poll", "0", "--activate", "fast")
    assert run_main(tmp_path, fake, *args) == 0
    assert fake.songs["id-1"].active == "fast"
    assert [call[0] for call in fake.calls] == ["ingest", "reprocess"]  # fast was made last: nothing to switch


def test_activate_overrides_the_option_a_song_was_on_before(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    fake.songs["id-9"] = FakeSong("id-9", song.title, ref_of(song), status="completed", stems=["high"], active="high")
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    assert run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast", "--poll", "0", "--activate", "fast") == 0
    assert fake.calls == [("reprocess", song.title, "fast")]
    assert fake.songs["id-9"].active == "fast"


def test_an_unknown_activate_option_is_refused_before_anything_runs(tmp_path: Path) -> None:
    path = write_list(tmp_path, [])
    with pytest.raises(SystemExit, match="2"):
        run_main(tmp_path, FakeKaraokeApi(), "run", "--list", str(path), "--activate", "bogus")


def test_run_exits_one_when_the_server_left_songs_unfinished(tmp_path: Path) -> None:
    fake = FakeKaraokeApi()
    fake.unreachable = True
    song = listed(tmp_path)
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    assert run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast", "--poll", "0") == 1


def test_an_unknown_option_is_refused_before_anything_runs(tmp_path: Path) -> None:
    path = write_list(tmp_path, [])
    with pytest.raises(SystemExit, match="2"):
        run_main(tmp_path, FakeKaraokeApi(), "run", "--list", str(path), "--options", "bogus")


def test_run_without_a_key_exits_two_and_says_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write_list(tmp_path, [])
    code = main(["run", "--list", str(path), "--env-file", str(tmp_path / "none")], env={}, transport=None)
    assert code == 2
    assert "KARAOKE_API_KEY" in capsys.readouterr().err


def test_status_prints_the_report_for_the_state_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeKaraokeApi()
    song = listed(tmp_path)
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast", "--poll", "0")
    capsys.readouterr()
    assert main(["status", "--state", str(tmp_path / "state.json"), "--options", "fast,high"], env={}) == 0
    assert capsys.readouterr().out == (
        "songs: 1\noption  done  pending  failed\nfast       1        0       0\nhigh       0        1       0\n"
    )


def test_status_with_a_list_counts_songs_the_runner_has_not_reached_as_pending(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_list(tmp_path, [("A", "One", "/1.wav", "high"), ("B", "Two", "/2.wav", "high")])
    assert main(["status", "--state", str(tmp_path / "state.json"), "--list", str(path), "--options", "fast"], env={}) == 0
    assert "songs: 2\noption  done  pending  failed\nfast       0        2       0\n" in capsys.readouterr().out
    assert not (tmp_path / "state.json").exists()  # looking changes nothing


def test_retry_puts_failed_options_back_to_pending(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeKaraokeApi()
    fake.rejected_titles.add("Open Strings")
    song = listed(tmp_path)
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast", "--poll", "0")
    assert main(["retry", "--state", str(tmp_path / "state.json")], env={}) == 0
    assert capsys.readouterr().out.strip().endswith("1 failed option back to pending")
    assert StateFile(tmp_path / "state.json").load()[song.name].options["fast"].state == "pending"


def record_posts(fake: FakeKaraokeApi, monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """The body of every POST the fake receives."""
    bodies: list[bytes] = []
    handle = fake.handle

    def spy(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            bodies.append(request.content)
        return handle(request)

    monkeypatch.setattr(fake, "handle", spy)
    return bodies


class FakeFfmpeg:
    """Stands in for subprocess.run: ffprobe answers a duration, ffmpeg writes the converted file."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if command[0] == "ffmpeg":
            Path(command[-1]).write_bytes(b"flac bytes")
        return subprocess.CompletedProcess(command, 0, stdout="6.04\n", stderr="")


def test_audio_in_a_format_the_api_refuses_is_converted_to_flac_and_the_duration_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ffmpeg = FakeFfmpeg()
    monkeypatch.setattr(subprocess, "run", ffmpeg)
    fake = FakeKaraokeApi()
    sent = record_posts(fake, monkeypatch)
    song = listed(tmp_path)
    wma = tmp_path / "song.wma"
    wma.write_bytes(Path(song.path).read_bytes())
    path = write_list(tmp_path, [(song.artist, song.title, str(wma), "high")])
    assert run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast", "--poll", "0") == 0
    assert [c[0] for c in ffmpeg.commands] == ["ffmpeg", "ffprobe"]
    upload = sent[0]
    assert b'filename="audio.flac"' in upload
    manifest = re.search(rb'\{"title".*?\}', upload)
    assert manifest is not None
    assert json.loads(manifest.group())["duration"] == 6.0
    assert not Path(ffmpeg.commands[0][-1]).exists()  # the converted copy is removed


def test_a_missing_ffprobe_just_leaves_the_duration_out(monkeypatch: pytest.MonkeyPatch) -> None:
    def absent(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(command[0])

    monkeypatch.setattr(subprocess, "run", absent)
    assert batch_runner.probe_duration(Path("audio.wav")) is None


def test_an_env_file_without_the_key_is_a_config_error(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("OTHER=1\n")
    with pytest.raises(ConfigError, match="KARAOKE_API_KEY"):
        read_api_key({}, env_file)


def test_audio_that_cannot_be_converted_fails_the_song_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", broken)
    song = listed(tmp_path)
    wma = tmp_path / "song.wma"
    wma.write_bytes(Path(song.path).read_bytes())
    path = write_list(tmp_path, [(song.artist, song.title, str(wma), "high")])
    assert run_main(tmp_path, FakeKaraokeApi(), "run", "--list", str(path), "--options", "fast", "--poll", "0") == 0
    reason = StateFile(tmp_path / "state.json").load()[song.name].options["fast"].reason
    assert reason is not None
    assert reason.startswith("could not convert song.wma to flac")


def test_a_song_without_a_known_duration_is_uploaded_without_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batch_runner, "probe_duration", lambda _path: None)
    fake = FakeKaraokeApi()
    seen = record_posts(fake, monkeypatch)
    song = listed(tmp_path)
    path = write_list(tmp_path, [(song.artist, song.title, song.path, "high")])
    run_main(tmp_path, fake, "run", "--list", str(path), "--options", "fast", "--poll", "0")
    assert b"duration" not in next(body for body in seen if b'"title"' in body)
