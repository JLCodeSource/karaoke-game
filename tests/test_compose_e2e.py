"""The e2e compose stack binds no host folder: docker creates a missing one as root, which blocks `git worktree remove`."""

import re

import pytest

from shared.testing.redpanda_options import broker_options
from tests.compose_support import ROOT, e2e_config, e2e_volumes, environ_without, stack_environment
from tests.script_support import script_function

HOST_FOLDER_SETTINGS = ("MUSIC_DIR", "MUSIC_HOST_ROOT", "KARAOKE_DATA_DIR", "MINIO_DATA_DIR", "POSTGRES_DATA_DIR")


def test_the_e2e_stack_bind_mounts_no_data_folder_from_the_worktree() -> None:
    """With nothing set, the base file would mount ~/Music, a folder of the user's own that the e2e stack has no business with.

    The certificate folder is the exception: the stack cannot start without one, so scripts/test-changed.sh always sets
    REDPANDA_TLS_DIR to a private temporary folder (and compose does not create a missing one)."""
    env = environ_without(*HOST_FOLDER_SETTINGS, "CADDY_DATA_DIR") | {
        "REDPANDA_TLS_DIR": "/nonexistent/tls",
        "COMPOSE_PROFILES": "https,mcp",  # Caddy's data folder too: the e2e step starts it for the MCP server's test
    }
    mounts = [
        (name, volume["source"])
        for name, service in e2e_config(env).items()
        for volume in service.get("volumes", [])
        if volume["type"] == "bind" and volume["source"].startswith(str(ROOT / "data"))
    ]
    assert mounts == []


def test_the_e2e_app_registers_the_music_stub_folder_when_the_database_is_upgraded() -> None:
    """The "Your music" and library e2e start from the mounted folder as the first folder: the base file registers
    nothing, so the e2e stack asks for the old scan-at-upgrade behaviour."""
    environment = e2e_config(environ_without("HOST_PORT_"))["karaoke-app"]["environment"]
    assert environment["MUSIC_AUTO_ADD"] == "1"


# Each Redpanda reserves ~11,000 of the kernel's 65,536 async I/O slots (fs.aio-max-nr), and the live stack, every run's
# test servers and the e2e stack all hold one: with the limit used up the next one dies at startup with "Could not setup
# Async I/O" and the e2e tests find nothing on the Kafka port. The cap on networking blocks brings one down to ~2,000, and
# polling the network with epoll leaves async I/O to the disk alone, ~1,000.
FEW_AIO_SLOTS = pytest.mark.parametrize("flag", ["--max-networking-io-control-blocks=1000", "--reactor-backend=epoll"])


@FEW_AIO_SLOTS
def test_the_e2e_redpanda_reserves_few_kernel_aio_slots(flag: str) -> None:
    command = " ".join(str(c) for c in e2e_config(environ_without("HOST_PORT_"))["redpanda"]["command"])
    assert flag in command


@FEW_AIO_SLOTS
def test_every_test_broker_reserves_few_kernel_aio_slots(flag: str) -> None:
    """The throwaway servers of scripts/test-changed.sh and the pytest-started broker take their options from one place."""
    assert flag in broker_options(1, 2, 3, "u", "p")


GIB = 1024**3


def test_the_e2e_redpanda_data_volume_is_big_enough_that_redpanda_does_not_think_it_is_full() -> None:
    """Redpanda's partition balancer counts the space each partition may take, not what it has written. On the 512 MiB tmpfs
    ten one-partition topics (168 KiB written, 1% used) made it report `full nodes: 1` and the balancer `stalled`; on 1 GiB
    the same topics left it `ready`. The volume is a RAM-backed cap that only fills with what is written, so a roomy one
    costs nothing."""
    options = e2e_volumes(environ_without("HOST_PORT_"))["redpanda-data"]["driver_opts"]["o"]
    match = re.search(r"size=(\d+)([mg])", options)
    assert match, options
    assert int(match[1]) * {"m": 1024**2, "g": GIB}[match[2]] >= 2 * GIB


def test_the_e2e_separator_keeps_to_its_share_of_the_cores() -> None:
    """Separation takes every core it is given: stacks at once would each grab the whole machine."""
    env = stack_environment(E2E_SEPARATOR_CPUS="3", REDPANDA_TLS_DIR="/nonexistent/tls")
    separator = e2e_config(env)["separation-service"]
    assert float(str(separator["cpus"])) == 3
    environment = separator["environment"]
    assert isinstance(environment, dict)
    assert environment["OMP_NUM_THREADS"] == "3"


def test_the_e2e_step_gives_each_stack_the_cores_over_the_slot_count() -> None:
    assert "export E2E_SEPARATOR_CPUS=" in script_function("e2e_environment")
