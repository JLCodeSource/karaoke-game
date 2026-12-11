"""A test marked `timing` asserts how long something takes, so it takes the machine's one timing slot: no two such tests run
at once, whichever run they are in. Everything else stays side by side."""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

SUITE = """
    import os, time, pytest

    {mark}
    def test_takes_a_while():
        started = time.monotonic()
        time.sleep(1.5)
        with open(os.environ["SPAN"], "w") as span:
            span.write(f"{{started}} {{time.monotonic()}}")
"""


def two_runs_at_once(tmp_path: Path, mark: str) -> list[tuple[float, float]]:
    """Two pytest runs of one test (decorated with MARK) started together; when each test ran, earliest first."""
    suite = tmp_path / "test_slow.py"
    suite.write_text(textwrap.dedent(SUITE.format(mark=mark)))
    command = [sys.executable, "-m", "pytest", "-q", "--noconftest", "-p", "shared.testing.servers", "-p", "no:cacheprovider"]
    runs = []
    for name in ("first", "second"):
        env = os.environ | {"SPAN": str(tmp_path / name), "KARAOKE_TIMING_LOCK": str(tmp_path / "timing.lock")}
        runs.append(subprocess.Popen([*command, str(suite)], cwd=ROOT, env=env))  # noqa: S603 -- this interpreter
    assert [run.wait(timeout=60) for run in runs] == [0, 0]
    spans = [(tmp_path / name).read_text().split() for name in ("first", "second")]
    return sorted((float(start), float(end)) for start, end in spans)


def test_two_runs_never_run_their_timing_tests_at_once(tmp_path: Path) -> None:
    (_, first_ended), (second_started, _) = two_runs_at_once(tmp_path, "@pytest.mark.timing")
    assert second_started >= first_ended


def test_other_tests_still_run_side_by_side(tmp_path: Path) -> None:
    (_, first_ended), (second_started, _) = two_runs_at_once(tmp_path, "")
    assert second_started < first_ended


@pytest.mark.parametrize("name", ["test_high_throughput_real", "test_concurrent_producers_real"])
def test_the_throughput_tests_take_the_timing_slot(name: str) -> None:
    text = (ROOT / "karaoke_app" / "tests" / "shared" / "test_redpanda.py").read_text()
    above = text[: text.index(f"def {name}(")].rsplit("\n\n", 1)[1]
    assert "@pytest.mark.timing" in above
