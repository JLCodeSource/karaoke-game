"""The TV's desk: which remotes are connected, and whether someone asked for a mic code.

* ``PUT    /api/v1/tv/remotes/{remote_id}``  a remote says it is connected, and again every few seconds
* ``DELETE /api/v1/tv/remotes/{remote_id}``  a remote disconnects: the TV forgets it at once
* ``POST   /api/v1/tv/mic``                  a remote asks the TV to show a mic (phone) code
* ``GET    /api/v1/tv/events``               server-sent events: ``tv`` with ``{"remotes": n, "mic": n}`` on every change

Like the queue, no sign-in: every screen at the party may use it, and changes from another site's page are refused. The
desk holds a count and a request number, nothing else: a remote id is a random token its page made, the mic request
carries nothing, and the code itself is only ever drawn by the TV. A remote that goes quiet (a closed tab) is
forgotten after ``REMOTE_TTL_SECONDS``.
"""

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Path, Response, status
from fastapi.responses import StreamingResponse
from starlette.requests import Request

from rate_limit import same_origin_and_limited

REMOTE_TTL_SECONDS = 45.0
MAX_REMOTES = 50  # a party has a handful; more is a client gone wrong, and the stalest goes first
KEEPALIVE_SECONDS = 15.0
CHECK_SECONDS = 5.0  # how often the stream looks for a remote that went quiet

router = APIRouter()
desk_changes = same_origin_and_limited("tv-desk", lambda settings: settings.rate_limit_queue)
RemoteId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{8,40}$")]


class TvDesk:
    def __init__(self, ttl: float = REMOTE_TTL_SECONDS) -> None:
        self.ttl = ttl
        self._seen: dict[str, float] = {}  # remote id -> when it last said it was there
        self._mic = 0
        self._changed = asyncio.Event()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    def state(self, now: float) -> dict[str, int]:
        self._seen = {key: seen for key, seen in self._seen.items() if now - seen < self.ttl}
        return {"remotes": len(self._seen), "mic": self._mic}

    def beat(self, remote_id: str, now: float) -> None:
        new = remote_id not in self._seen
        self._seen.pop(remote_id, None)
        self._seen[remote_id] = now
        while len(self._seen) > MAX_REMOTES:
            del self._seen[next(iter(self._seen))]
        if new:
            self._wake()

    def leave(self, remote_id: str) -> None:
        if self._seen.pop(remote_id, None) is not None:
            self._wake()

    def ask_mic(self) -> None:
        self._mic += 1
        self._wake()

    async def wait_for_change(self, within: float) -> None:
        with contextlib.suppress(TimeoutError):  # nothing changed within the time: the caller looks again
            await asyncio.wait_for(self._changed.wait(), within)


_desk = TvDesk()


def get_desk() -> TvDesk:
    return _desk


async def tv_events(
    desk: TvDesk, disconnected: Callable[[], Awaitable[bool]], keepalive: float = KEEPALIVE_SECONDS
) -> AsyncIterator[str]:
    """The event stream: the desk's state at once, then each change, with comments to keep it open."""
    shown = desk.state(time.monotonic())
    yield f"event: tv\ndata: {json.dumps(shown)}\n\n"
    quiet = 0.0
    step = min(keepalive, CHECK_SECONDS)
    while not await disconnected():
        await desk.wait_for_change(step)
        now = desk.state(time.monotonic())
        if now != shown:
            shown, quiet = now, 0.0
            yield f"event: tv\ndata: {json.dumps(shown)}\n\n"
            continue
        quiet += step
        if quiet >= keepalive:
            quiet = 0.0
            yield ": keepalive\n\n"


@router.put("/api/v1/tv/remotes/{remote_id}", status_code=204, dependencies=desk_changes)
async def remote_here(remote_id: RemoteId) -> Response:
    get_desk().beat(remote_id, time.monotonic())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/api/v1/tv/remotes/{remote_id}", status_code=204, dependencies=desk_changes)
async def remote_gone(remote_id: RemoteId) -> Response:
    get_desk().leave(remote_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/api/v1/tv/mic", status_code=204, dependencies=desk_changes)
async def ask_for_a_mic() -> Response:
    get_desk().ask_mic()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/v1/tv/events")
async def tv_event_stream(request: Request) -> StreamingResponse:
    return StreamingResponse(
        tv_events(get_desk(), request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
