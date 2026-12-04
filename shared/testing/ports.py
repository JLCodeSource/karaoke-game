"""Free host ports for test servers and stacks, picked below the kernel's ephemeral range.

    python3 -m shared.testing.ports N      prints N distinct free ports, one per line

Binding port 0 gets a port from the ephemeral range (/proc/sys/net/ipv4/ip_local_port_range), which outgoing connections and
every other program's port-0 binds share. A port picked that way and released for docker to bind can be taken in between, and
on a busy machine it is ("address already in use"). Below that range the kernel hands out nothing by itself, so a port found
free there stays free unless a program asks for it by number. LOWEST keeps clear of the live stack's default host ports
(docker-compose.yml, the highest being 19644). Standard library only: the system python3 runs it.
"""

import random
import socket
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

LOWEST = 20000


def lowest() -> int:
    return LOWEST


RANGE_FILE = Path("/proc/sys/net/ipv4/ip_local_port_range")


def ephemeral_low() -> int:
    """The lowest port the kernel hands out by itself."""
    return int(RANGE_FILE.read_text().split()[0])


def candidates() -> Iterator[int]:
    """Every port from LOWEST up to the ephemeral range, in random order, so runs at once rarely try the same ones."""
    pool = list(range(LOWEST, ephemeral_low()))
    random.shuffle(pool)
    return iter(pool)


def free_ports(count: int) -> list[int]:
    """COUNT distinct ports that could be bound on 127.0.0.1 just now; each is held until all are chosen."""
    picked: list[int] = []
    with ExitStack() as held:
        for port in candidates():
            if len(picked) == count:
                break
            sock = held.enter_context(socket.socket())
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            picked.append(port)
    return picked


if __name__ == "__main__":
    print("\n".join(map(str, free_ports(int(sys.argv[1]) if len(sys.argv) > 1 else 1))))
