"""The timing slot (a pytest plugin, loaded with shared/testing/servers.py): a test marked ``timing`` asserts how long
something takes, so it runs only while its run holds the one slot of the machine, and no other run's timing test slows it.
"""

import fcntl
import os
from collections.abc import Generator
from pathlib import Path

import pytest

# The one slot, across every run on the machine, for tests that assert how long something takes (KARAOKE_TIMING_LOCK)
TIMING_LOCK = "/tmp/karaoke-timing.lock"  # noqa: S108 - shared by every run on purpose


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "timing: asserts a duration, so no two such tests run at once on this machine")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, object, object]:
    """A `timing` test, its fixtures included, runs only while its run holds the machine's timing slot."""
    if item.get_closest_marker("timing") is None:
        return (yield)
    with Path(os.environ.get("KARAOKE_TIMING_LOCK") or TIMING_LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # released when the file closes
        return (yield)
