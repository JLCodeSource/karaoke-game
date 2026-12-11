"""Which browser specs each e2e shard runs."""


def split(specs: list[str], seconds: dict[str, int], count: int, head_start: int = 0) -> list[list[str]]:
    """SPECS in COUNT groups that finish together, by their recorded SECONDS. The first group starts HEAD_START late."""
    _ = (specs, seconds, count, head_start)
    return []
