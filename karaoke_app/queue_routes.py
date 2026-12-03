"""HTTP API of the shared singing queue.

* ``GET    /api/v1/queue``                  the turn being sung and the waiting turns, with a version number
* ``POST   /api/v1/queue``                  queue a turn: ``{song_id, singers, fair}`` (no singers = open to anyone)
* ``POST   /api/v1/queue/next``             finish the current turn and start the next one
* ``POST   /api/v1/queue/{entry_id}/move``  ``{by: -1 | 1}``: one place earlier or later
* ``DELETE /api/v1/queue/{entry_id}``       take a turn out
* ``GET    /api/v1/queue/events``           server-sent events: ``queue`` with the new version on every change

No API key and no sign-in: every screen at the party edits the queue, guests included. The changes are refused
when they come from another site's page (same_origin), so a page a guest visits can't edit the queue behind them.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from deps import get_queue
from error_handlers import refusal
from players_routes import MaybePlayerDep
from rate_limit import same_origin_and_limited
from shared.schemas.song_package import SONG_ID_PATTERN
from singing_queue import SingingQueue, SongNotReadyError, Turn, UnknownSongError

router = APIRouter()
queue_changes = same_origin_and_limited("queue", lambda settings: settings.rate_limit_queue)
KEEPALIVE_SECONDS = 15.0


class QueueTurn(BaseModel):
    entry_id: str
    song_id: str
    title: str
    artist: str | None
    singers: list[str]
    status: str


class QueueView(BaseModel):
    version: int
    turns: list[QueueTurn]


class AddTurn(BaseModel):
    song_id: str = Field(pattern=SONG_ID_PATTERN)
    singers: list[str] = Field(default_factory=list, max_length=10)
    fair: bool = False


class Move(BaseModel):
    by: Literal[-1, 1]


class NextTurn(BaseModel):
    turn: QueueTurn | None


def require_queue(queue: Annotated[SingingQueue | None, Depends(get_queue)]) -> SingingQueue:
    if queue is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The shared queue needs the catalog database")
    return queue


Queue = Annotated[SingingQueue, Depends(require_queue)]


def _out(turn: Turn) -> QueueTurn:
    return QueueTurn(**turn.__dict__)


@router.get("/api/v1/queue")
async def get_queue_view(queue: Queue) -> QueueView:
    version = queue.version
    return QueueView(version=version, turns=[_out(t) for t in await queue.turns()])


@router.post("/api/v1/queue", status_code=status.HTTP_201_CREATED, dependencies=queue_changes)
async def add_turn(body: AddTurn, queue: Queue, player: MaybePlayerDep) -> QueueTurn:
    try:
        return _out(await queue.add(body.song_id, body.singers, fair=body.fair, player=player))
    except UnknownSongError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    except SongNotReadyError as err:
        raise refusal(status.HTTP_409_CONFLICT, "Song is not ready to sing", err, f"queue add of {body.song_id}") from err


@router.post("/api/v1/queue/next", dependencies=queue_changes)
async def next_turn(queue: Queue) -> NextTurn:
    turn = await queue.next()
    return NextTurn(turn=_out(turn) if turn else None)


@router.post("/api/v1/queue/{entry_id}/move", status_code=status.HTTP_204_NO_CONTENT, dependencies=queue_changes)
async def move_turn(entry_id: str, body: Move, queue: Queue) -> Response:
    if not await queue.move(entry_id, body.by):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such waiting turn")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/api/v1/queue/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=queue_changes)
async def remove_turn(entry_id: str, queue: Queue) -> Response:
    try:
        removed = await queue.remove(entry_id)
    except ValueError:  # not a UUID
        removed = False
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such turn")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def queue_events(
    queue: SingingQueue, disconnected: Callable[[], Awaitable[bool]], keepalive: float = KEEPALIVE_SECONDS
) -> AsyncIterator[str]:
    """The event stream: the current version at once, then each new version, with comments to keep it open."""
    seen = queue.version
    yield f"event: queue\ndata: {seen}\n\n"
    while not await disconnected():
        version = await queue.wait_for_change(seen, keepalive)
        if version != seen:
            seen = version
            yield f"event: queue\ndata: {version}\n\n"
        else:
            yield ": keepalive\n\n"


@router.get("/api/v1/queue/events")
async def queue_event_stream(request: Request, queue: Queue) -> StreamingResponse:
    return StreamingResponse(
        queue_events(queue, request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
