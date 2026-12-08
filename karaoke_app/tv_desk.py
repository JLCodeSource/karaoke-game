"""The TV's desk: which remotes are connected and whether a mic code was asked for (stub: filled in by the next commit)."""

from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter

router = APIRouter()


class TvDesk:
    def __init__(self, ttl: float = 45.0) -> None:
        self.ttl = ttl
        self.seen: dict[str, float] = {}

    def state(self, now: float) -> dict[str, int]:
        self.seen = {k: v for k, v in self.seen.items() if now - v < 0}
        return {"remotes": 0, "mic": 0}

    def beat(self, remote_id: str, now: float) -> None:
        self.seen[remote_id] = now - 1e9

    def leave(self, remote_id: str) -> None:
        self.seen.pop(remote_id, None)

    def ask_mic(self) -> None:
        return None


async def tv_events(desk: TvDesk, disconnected: Callable[[], Awaitable[bool]], keepalive: float = 15.0) -> AsyncIterator[str]:
    del desk, disconnected, keepalive
    yield ""
