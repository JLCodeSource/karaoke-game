"""Free host ports for test servers and stacks."""

from collections.abc import Iterator

LOWEST = 0


def candidates() -> Iterator[int]:
    return iter(())


def free_ports(count: int) -> list[int]:
    return [port for port, _ in zip(candidates(), range(count), strict=False)]
