"""ops/systemd/: the weekly user timer that cleans up after the test runs (docs/testing.md says how to install it).

It runs the reaper (shared/testing/reaper.py) and prunes the dangling volumes labelled karaoke-test, and nothing else: not
the game's compose stack, not named volumes, not images or the build cache.
"""

import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "ops" / "systemd" / "karaoke-test-cleanup.service"
TIMER = ROOT / "ops" / "systemd" / "karaoke-test-cleanup.timer"


def unit(path: Path) -> dict[str, dict[str, list[str]]]:
    """A systemd unit file as section -> key -> values (a key such as ExecStart may repeat)."""
    sections: dict[str, dict[str, list[str]]] = {}
    current: dict[str, list[str]] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            current = sections.setdefault(line.strip("[]"), {})
        else:
            key, value = line.split("=", 1)
            current.setdefault(key.strip(), []).append(value.strip())
    return sections


def commands() -> list[list[str]]:
    assert SERVICE.exists()
    return [shlex.split(line) for line in unit(SERVICE)["Service"]["ExecStart"]]


def test_the_timer_runs_the_cleanup_weekly_and_catches_up_after_downtime() -> None:
    assert TIMER.exists()
    timer = unit(TIMER)
    assert timer["Timer"]["OnCalendar"] == ["weekly"]
    assert timer["Timer"]["Persistent"] == ["true"]  # a week the machine was off runs at the next boot
    assert timer["Install"]["WantedBy"] == ["timers.target"]
    assert TIMER.stem == SERVICE.stem  # the timer starts the service of its own name


def test_the_cleanup_is_a_one_shot_run_from_the_checkout() -> None:
    assert SERVICE.exists()
    service = unit(SERVICE)["Service"]
    assert service["Type"] == ["oneshot"]
    assert service["WorkingDirectory"] == ["@REPO@"]  # the install command fills in the checkout


def test_the_cleanup_reaps_then_prunes_only_labelled_dangling_volumes() -> None:
    assert commands() == [
        ["python3", "-m", "shared.testing.reaper"],
        ["docker", "volume", "prune", "--force", "--filter", "label=karaoke-test"],
    ]


def test_the_cleanup_never_prunes_named_volumes_images_or_the_build_cache() -> None:
    for command in commands():
        assert "--all" not in command
        assert "-a" not in command
        assert command[:2] not in (["docker", "system"], ["docker", "image"], ["docker", "builder"])
