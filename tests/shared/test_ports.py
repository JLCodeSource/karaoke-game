"""shared/testing/ports.py picks the host ports test servers and e2e stacks publish. It picks them below the kernel's
ephemeral range: a port the kernel hands out for port 0 is one it also gives outgoing connections and other programs'
port-0 binds, so it can be taken between the pick and docker's bind (a full check once failed so, beside a program
holding 1,500 ephemeral ports)."""

import ipaddress
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from shared.testing import ports, servers

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def claims(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claims of this test's own, so ports other runs hold (and the ones it takes) never meet."""
    monkeypatch.setenv("KARAOKE_PORT_CLAIMS", str(tmp_path / "claims"))
    return tmp_path / "claims"


def in_band(port: int) -> bool:
    """Whether PORT is in this project's band: from ports.lowest() up to the ephemeral range."""
    return ports.lowest() <= port < ports.ephemeral_low()


def test_the_ports_are_distinct_and_below_the_ephemeral_range() -> None:
    picked = ports.free_ports(12)
    assert len(set(picked)) == 12
    assert all(map(in_band, picked))


OTHER_PROJECTS_BAND = range(10000, 30000)  # chisel-rs's test harness: 10000-19999 (go test), 20000-29999 (its matrix)
LIVE_STACK_HIGHEST = 19644  # the highest default host port in docker-compose.yml


def test_the_band_stays_clear_of_the_other_projects_band_and_the_live_stack() -> None:
    assert ports.lowest() >= OTHER_PROJECTS_BAND.stop
    assert ports.lowest() > LIVE_STACK_HIGHEST


def test_the_band_starts_where_karaoke_test_port_low_says(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KARAOKE_TEST_PORT_LOW", "31000")
    assert ports.lowest() == 31000
    assert all(31000 <= port < ports.ephemeral_low() for port in ports.free_ports(5))


def test_each_port_can_be_bound_once_picked() -> None:
    for port in ports.free_ports(5):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))


def os_port() -> int:
    """A port the OS reports free just now (bound to port 0 and released): no other run's choice can collide with it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def held() -> Iterator[int]:
    """A port this test holds open, chosen by the OS, so a run beside it never holds the same one."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        yield sock.getsockname()[1]


def test_a_port_in_use_is_never_picked(held: int, monkeypatch: pytest.MonkeyPatch) -> None:
    free = [os_port(), os_port()]
    while free[0] == free[1]:  # the OS may hand the same released port out twice in a row
        free[1] = os_port()
    monkeypatch.setattr(ports, "candidates", lambda: iter([held, *free]))
    assert ports.free_ports(2) == free


def test_the_command_line_prints_one_port_per_line() -> None:
    result = subprocess.run(  # noqa: S603 -- the interpreter running these tests
        [sys.executable, "-m", "shared.testing.ports", "3"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    picked = [int(line) for line in result.stdout.split()]
    assert len(set(picked)) == 3
    assert all(map(in_band, picked))


LIB = ROOT / "scripts" / "test-changed-lib.sh"


def lib(script: str) -> list[int]:
    """Run SCRIPT after sourcing scripts/test-changed-lib.sh from the repo root; return the numbers it prints."""
    result = subprocess.run(  # noqa: S603 -- arguments from the tests
        ["bash", "-c", f'source "{LIB}"; {script}'],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return [int(word) for word in result.stdout.split()]


def test_the_e2e_stack_publishes_ports_below_the_ephemeral_range() -> None:
    published = lib("e2e_ports; env | grep '^HOST_PORT_' | cut -d= -f2")
    assert len(published) == 10
    assert all(map(in_band, published))


def test_the_scripts_test_servers_take_ports_below_the_ephemeral_range() -> None:
    (port,) = lib("free_port")
    assert in_band(port)


def test_the_python_test_servers_take_ports_below_the_ephemeral_range() -> None:
    assert in_band(servers.free_port())


def test_the_fresh_install_stack_takes_its_ports_from_here() -> None:
    fresh_install = (ROOT / "tests" / "e2e" / "test_fresh_install.py").read_text()
    assert "from shared.testing.ports import free_ports" in fresh_install
    assert "def free_ports" not in fresh_install


def test_a_free_subnet_overlaps_none_taken_nor_dockers_own_pools() -> None:
    taken = ["10.0.0.0/9", "10.200.0.0/16", "172.17.0.0/16"]
    for _ in range(50):
        subnet = ipaddress.IPv4Network(ports.free_subnet(taken))
        assert subnet.prefixlen == 24
        assert subnet.subnet_of(ipaddress.IPv4Network("10.0.0.0/8"))
        assert not any(subnet.overlaps(ipaddress.ip_network(t)) for t in taken)


def only(monkeypatch: pytest.MonkeyPatch, *offered: int) -> None:
    monkeypatch.setattr(ports, "candidates", lambda: iter(offered))


def test_a_port_a_live_run_holds_is_not_picked_again_before_docker_binds_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """An e2e run builds its images for minutes between picking its ports and binding them: another run must not pick
    them meanwhile, though nothing listens on them yet."""
    first, second = 31001, 31002
    only(monkeypatch, first, second)
    assert ports.free_ports(1, owner=os.getpid()) == [first]
    assert ports.free_ports(1, owner=os.getpid()) == [second]


def test_a_dead_runs_ports_are_picked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    gone = subprocess.Popen(["true"])  # noqa: S607
    gone.wait()
    only(monkeypatch, 31001)
    assert ports.free_ports(1, owner=gone.pid) == [31001]
    assert ports.free_ports(1, owner=os.getpid()) == [31001]


def test_the_scripts_ports_are_claimed_for_the_script(claims: Path) -> None:
    """The python that picks them exits at once: the run that publishes them is the shell."""
    port, shell = lib("free_port; echo $$")
    assert (claims / str(port)).read_text().split()[0] == str(shell)
