"""HTTP API of the shared singing queue.

* ``GET    /api/v1/queue``                  the turn being sung and the waiting turns, with a version number
* ``POST   /api/v1/queue``                  queue a turn: ``{song_id, singers, fair}`` (no singers = open to anyone)
* ``POST   /api/v1/queue/next``             finish the current turn and start the next one
* ``POST   /api/v1/queue/{entry_id}/move``  ``{by: -1 | 1}``: one place earlier or later
* ``DELETE /api/v1/queue/{entry_id}``       take a turn out
* ``GET    /api/v1/queue/events``           server-sent events: ``queue`` with the new version on every change

No API key and no sign-in: every screen at the party queues turns and starts the next one, guests included. Moving
or removing a turn is for the browser that queued it (its ``karaoke_guest`` cookie) or a host, whose changes are
logged (docs/security/hosts.md). The changes are refused when they come from another site's page (same_origin), so a
page a guest visits can't edit the queue behind them.
"""

import hashlib
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from auth import get_host_audit
from client_guards import over_https
from deps import get_queue
from error_handlers import refusal
from host_audit import Actor, HostAudit, log_route_change
from players import Accounts, PlayerInfo
from players_routes import COOKIE, MaybePlayerDep
from queue_rules import clean_singers, same_owner
from rate_limit import same_origin_and_limited
from shared.schemas.song_package import SONG_ID_PATTERN
from singing_queue import (
    Asking,
    NoPlaceError,
    NothingAskedError,
    NotYourTurnError,
    SingingQueue,
    SongNotReadyError,
    Turn,
    UnknownSongError,
    UnknownTurnError,
)

router = APIRouter()
queue_changes = same_origin_and_limited("queue", lambda settings: settings.rate_limit_queue)
KEEPALIVE_SECONDS = 15.0
GUEST_COOKIE = "karaoke_guest"  # names a guest's browser, so they can change the turns they queued
GUEST_DAYS = 30
NOBODY = "nobody"  # the owner of a browser that has queued nothing: matches no turn


class QueueTurn(BaseModel):
    entry_id: str
    song_id: str
    title: str
    artist: str | None
    singers: list[str]
    status: str
    mine: bool = False  # this browser queued it, so it may move or remove it
    has_account: bool = False  # the turn is a signed-in singer's, so it can keep a video (never says whose)
    duet_seconds: int | None = None  # how long another phone may still join it as a duet
    takeover_seconds: int | None = None  # how long another phone may still ask to take it over
    takeover_by: str | None = None  # who is asking; only the queuer and hosts are told


class QueueView(BaseModel):
    version: int
    turns: list[QueueTurn]
    host: bool = False  # the viewer is a host: they may move or remove any turn


class AddTurn(BaseModel):
    song_id: str = Field(pattern=SONG_ID_PATTERN)
    singers: list[str] = Field(default_factory=list, max_length=10)
    fair: bool = False


class Duet(BaseModel):
    name: str = Field(default="", max_length=100)  # a guest's; a signed-in singer joins under their own


class Answer(BaseModel):
    accept: bool


class Move(BaseModel):
    by: Literal[-1, 1]


class NextTurn(BaseModel):
    turn: QueueTurn | None


def require_queue(queue: Annotated[SingingQueue | None, Depends(get_queue)]) -> SingingQueue:
    if queue is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The shared queue needs the catalog database")
    return queue


Queue = Annotated[SingingQueue, Depends(require_queue)]


async def queue_host(request: Request) -> PlayerInfo | None:
    """The host signed in on this browser (with a second factor), who may change anyone's turn; else None."""
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    return await accounts.host_for(request.cookies.get(COOKIE)) if accounts is not None else None


Host = Annotated[PlayerInfo | None, Depends(queue_host)]


async def change_owner(
    request: Request, host: Host, audit: Annotated[HostAudit | None, Depends(get_host_audit)]
) -> str | None:
    """Whose turns this caller may move or remove: None for a host (anyone's), else this browser's own.

    A host's change goes into the audit log, as on the managing routes.
    """
    if host is None:
        return browser_owner(request) or NOBODY
    await log_route_change(audit, Actor(host.name, host.player_id), request)
    return None


Owner = Annotated[str | None, Depends(change_owner)]


def _guest(name: str) -> str:
    """The owner key of a guest's browser: a hash, so the database never holds the cookie itself."""
    return "guest:" + hashlib.sha256(name.encode()).hexdigest()[:40]


def browser_owner(request: Request) -> str | None:
    name = request.cookies.get(GUEST_COOKIE)
    return _guest(name) if name else None


def name_this_browser(request: Request, response: Response) -> str:
    """Give a guest's browser its random name, in the cookie; answer the owner key that goes with it."""
    name = secrets.token_urlsafe(24)
    response.set_cookie(
        key=GUEST_COOKIE,
        value=name,
        max_age=GUEST_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=over_https(request),
        path="/",
    )
    return _guest(name)


def _out(turn: Turn, me: str | None, *, host: bool = False) -> QueueTurn:
    mine = same_owner(turn.added_by, me)
    return QueueTurn(
        entry_id=turn.entry_id,
        song_id=turn.song_id,
        title=turn.title,
        artist=turn.artist,
        singers=turn.singers,
        status=turn.status,
        mine=mine,
        has_account=turn.has_account,
        duet_seconds=turn.duet_seconds,
        takeover_seconds=turn.takeover_seconds,
        takeover_by=turn.takeover_by if mine or host else None,
    )


def not_yours() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, "Only the guest who queued this turn, or a host, can change it")


@router.get("/api/v1/queue")
async def get_queue_view(request: Request, queue: Queue, host: Host) -> QueueView:
    version = queue.version
    me = browser_owner(request)
    return QueueView(
        version=version, turns=[_out(t, me, host=host is not None) for t in await queue.turns()], host=host is not None
    )


@router.post("/api/v1/queue", status_code=status.HTTP_201_CREATED, dependencies=queue_changes)
async def add_turn(body: AddTurn, queue: Queue, player: MaybePlayerDep, request: Request, response: Response) -> QueueTurn:
    me = browser_owner(request) or name_this_browser(request, response)
    try:
        return _out(await queue.add(body.song_id, body.singers, fair=body.fair, player=player, added_by=me), me)
    except UnknownSongError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    except SongNotReadyError as err:
        raise refusal(status.HTTP_409_CONFLICT, "Song is not ready to sing", err, f"queue add of {body.song_id}") from err


@router.post("/api/v1/queue/next", dependencies=queue_changes)
async def next_turn(request: Request, queue: Queue) -> NextTurn:
    turn = await queue.next()
    return NextTurn(turn=_out(turn, browser_owner(request)) if turn else None)


def singer_name(player: PlayerInfo | None, typed: str, doing: str) -> str:
    """Whose turn it would be: the signed-in player, else the guest's typed name (422 without one)."""
    name = player.name if player else next(iter(clean_singers([typed])), "")
    if not name:
        raise HTTPException(422, f"{doing} needs your name")
    return name


@router.post("/api/v1/queue/{entry_id}/duet", dependencies=queue_changes)
async def join_turn(entry_id: str, body: Duet, queue: Queue, player: MaybePlayerDep, request: Request) -> QueueTurn:
    name = singer_name(player, body.name, "A duet")
    try:
        return _out(await queue.join(entry_id, name), browser_owner(request))
    except UnknownTurnError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such turn") from err
    except NoPlaceError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "There is no place to join on this turn") from err


@router.post("/api/v1/queue/{entry_id}/takeover", status_code=status.HTTP_202_ACCEPTED, dependencies=queue_changes)
async def ask_takeover(
    entry_id: str, body: Duet, queue: Queue, player: MaybePlayerDep, request: Request, response: Response
) -> QueueTurn:
    name = singer_name(player, body.name, "Taking over")
    me = browser_owner(request) or name_this_browser(request, response)
    try:
        asking = Asking(name, player.player_id if player else None, me)
        return _out(await queue.ask_takeover(entry_id, asking), me)
    except UnknownTurnError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such turn") from err
    except NoPlaceError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "This turn cannot be asked for now") from err


@router.post("/api/v1/queue/{entry_id}/takeover/answer", status_code=status.HTTP_204_NO_CONTENT, dependencies=queue_changes)
async def answer_takeover(entry_id: str, body: Answer, queue: Queue, owner: Owner) -> Response:
    try:
        await queue.answer_takeover(entry_id, accept=body.accept, owner=owner)
    except UnknownTurnError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such turn") from err
    except NotYourTurnError as err:
        raise not_yours() from err
    except NothingAskedError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nobody is asking for this turn") from err
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/api/v1/queue/{entry_id}/move", status_code=status.HTTP_204_NO_CONTENT, dependencies=queue_changes)
async def move_turn(entry_id: str, body: Move, queue: Queue, owner: Owner) -> Response:
    try:
        moved = await queue.move(entry_id, body.by, owner=owner)
    except NotYourTurnError as err:
        raise not_yours() from err
    if not moved:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such waiting turn")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/api/v1/queue/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=queue_changes)
async def remove_turn(entry_id: str, queue: Queue, owner: Owner) -> Response:
    try:
        removed = await queue.remove(entry_id, owner=owner)
    except NotYourTurnError as err:
        raise not_yours() from err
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
