"""Free host ports for test servers and stacks, picked below the kernel's ephemeral range.

    python3 -m shared.testing.ports N      prints N distinct free ports, one per line

Binding port 0 gets a port from the ephemeral range (/proc/sys/net/ipv4/ip_local_port_range), which outgoing connections and
every other program's port-0 binds share. A port picked that way and released for docker to bind can be taken in between, and
on a busy machine it is ("address already in use"). Below that range the kernel hands out nothing by itself, so a port found
free there stays free unless a program asks for it by number.

The band is shared out between the projects that run tests on the same machine, so they never pick from each other's:

- 10000-19999 and 20000-29999: another project's test harness (kept privately)
- 30000 up to the ephemeral range (32768 by default, about 2,700 ports): this project's test servers and e2e stacks
- the live stack's default host ports are all below 20000 (docker-compose.yml)

KARAOKE_TEST_PORT_LOW moves the start of this project's band. Standard library only: the system python3 runs it.
"""

import ipaddress
import os
import random
import secrets
import socket
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

LOWEST = 30000


def lowest() -> int:
    """Where this project's band starts: KARAOKE_TEST_PORT_LOW, else LOWEST."""
    return int(os.environ.get("KARAOKE_TEST_PORT_LOW", LOWEST))


RANGE_FILE = Path("/proc/sys/net/ipv4/ip_local_port_range")


def ephemeral_low() -> int:
    """The lowest port the kernel hands out by itself."""
    return int(RANGE_FILE.read_text().split()[0])


def candidates() -> Iterator[int]:
    """Every port from lowest() up to the ephemeral range, in random order, so runs at once rarely try the same ones."""
    pool = list(range(lowest(), ephemeral_low()))
    random.shuffle(pool)
    return iter(pool)


def free_ports(count: int, owner: int | None = None) -> list[int]:
    """COUNT distinct ports that could be bound on 127.0.0.1 just now; each is held until all are chosen."""
    _ = owner  # not used yet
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


def free_subnet(taken: list[str]) -> str:
    """A random 10.x.y.0/24 that overlaps none of TAKEN (the subnets docker's networks hold: `docker network inspect`), for a
    compose project that must pin one. 10.0.0.0/8 is outside the pools docker hands out by itself (172.16.0.0/12,
    192.168.0.0/16), so docker never takes it meanwhile."""
    held = [ipaddress.ip_network(subnet) for subnet in taken]
    while True:
        candidate = ipaddress.IPv4Network(f"10.{secrets.randbelow(256)}.{secrets.randbelow(256)}.0/24")
        if not any(candidate.overlaps(subnet) for subnet in held):
            return str(candidate)


if __name__ == "__main__":
    print("\n".join(map(str, free_ports(int(sys.argv[1]) if len(sys.argv) > 1 else 1))))
