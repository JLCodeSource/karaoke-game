"""kill -9 on a real runner process: the state file alone brings the next process to the right (song, option)."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from scripts.batch_runner import StateFile
from tests.batch_support import listed
from tests.fake_karaoke_api import API_KEY, FakeKaraokeApi, serve

REPO = Path(__file__).resolve().parent.parent


def start(tmp_path: Path, base_url: str, label: str = "runner") -> subprocess.Popen[bytes]:
    """The runner's output goes to <label>.log in tmp_path, so a failure under load can say what the process was doing."""
    log = (tmp_path / f"{label}.log").open("wb")
    return subprocess.Popen(  # noqa: S603 (our own interpreter and module)
        [
            sys.executable,
            "-m",
            "scripts.batch_runner",
            "run",
            "--state",
            str(tmp_path / "state.json"),
            "--list",
            str(tmp_path / "matches.tsv"),
            "--base-url",
            base_url,
            "--options",
            "fast,high",
            "--poll",
            "0.05",
        ],
        cwd=REPO,
        stdout=log,
        stderr=subprocess.STDOUT,
        env={**os.environ, "KARAOKE_API_KEY": API_KEY},
    )


def high_state(tmp_path: Path, name: str) -> str | None:
    try:
        return StateFile(tmp_path / "state.json").load()[name].options["high"].state
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        return None


def report(tmp_path: Path) -> str:
    """What the runners printed, for the message of an assertion that fails because a process was slow or died."""
    logs = {log.name: log.read_text(errors="replace") for log in sorted(tmp_path.glob("*.log"))}
    return f"runner output: {logs}"


def test_kill_9_while_an_option_runs_then_a_new_process_finishes_without_queueing_it_again(tmp_path: Path) -> None:
    """Characterisation of acceptance criterion 1 on a real process (passes on arrival; the unit tests drive the cases)."""
    song = listed(tmp_path)
    (tmp_path / "matches.tsv").write_text(f"artist\ttitle\tmatched_path\n{song.artist}\t{song.title}\t{song.path}\n")
    fake = FakeKaraokeApi()
    fake.plan[(song.title, "high")] = ["stuck"]
    with serve(fake) as base_url:
        first = start(tmp_path, base_url)
        deadline = time.monotonic() + 120  # a loaded machine starts a Python process slowly
        while high_state(tmp_path, song.name) != "running":
            assert time.monotonic() < deadline, f"the runner never started the second option. {report(tmp_path)}"
            assert first.poll() is None, f"the runner exited early with {first.poll()}. {report(tmp_path)}"
            time.sleep(0.05)
        first.send_signal(signal.SIGKILL)
        assert first.wait(timeout=30) == -signal.SIGKILL
        fake.release(song.title)  # the server finishes the job while no runner is there
        second = start(tmp_path, base_url, "second")
        assert second.wait(timeout=120) == 0, report(tmp_path)
    assert fake.calls == [("ingest", song.title, "fast"), ("reprocess", song.title, "high")]
    assert StateFile(tmp_path / "state.json").load()[song.name].options["high"].state == "done"
    assert (tmp_path / "state.txt").read_text().startswith("songs: 1\n")
