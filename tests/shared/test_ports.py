"""shared/testing/ports.py picks the host ports test servers and e2e stacks publish. It picks them below the kernel's
ephemeral range: a port the kernel hands out for port 0 is one it also gives outgoing connections and other programs'
port-0 binds, so it can be taken between the pick and docker's bind (a full check once failed so, beside a program
holding 1,500 ephemeral ports)."""

import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from shared.testing import ports

ROOT = Path(__file__).resolve().parents[2]


def ephemeral_low() -> int:
    return int(Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()[0])


def test_the_ports_are_distinct_and_below_the_ephemeral_range() -> None:
    picked = ports.free_ports(12)
    assert len(set(picked)) == 12
    assert all(ports.LOWEST <= port < ephemeral_low() for port in picked)


def test_the_ports_stay_clear_of_the_live_stacks_defaults() -> None:
    assert ports.LOWEST > 19644  # the highest default host port in docker-compose.yml


def test_each_port_can_be_bound_once_picked() -> None:
    for port in ports.free_ports(5):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))


@pytest.fixture
def held() -> Iterator[int]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", ports.LOWEST))
        sock.listen()
        yield ports.LOWEST


def test_a_port_in_use_is_never_picked(held: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ports, "candidates", lambda: iter([held, held + 1, held + 2]))
    assert ports.free_ports(2) == [held + 1, held + 2]


def test_the_command_line_prints_one_port_per_line() -> None:
    result = subprocess.run(  # noqa: S603 -- the interpreter running these tests
        [sys.executable, "-m", "shared.testing.ports", "3"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    picked = [int(line) for line in result.stdout.split()]
    assert len(set(picked)) == 3
    assert all(port < ephemeral_low() for port in picked)
