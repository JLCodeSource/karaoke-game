"""A phone as the microphone and camera: pairing and a relay between the player page and the phone page.

* ``POST /api/v1/phone/rooms``                   open a room: ``{room, player_token, join_url, qr_svg}``. The join URL
  carries the phone's token in its ``#`` fragment, so it never reaches a server log or a Referer header.
* ``WS   /api/v1/phone/rooms/{room}/ws``         ``?role=player|phone&token=...[&resume=...][&release=1]``; closes with
  4401 for a wrong token, 4404 for an unknown or ended room, 4403 for a page on another site, 4423 for a second phone
  while the first is live, 4429 for too many joins or frames, 4400 for a frame its side does not send and 1009 for one
  that is too big. A player that joins with ``release=1`` (the TV's turn for a new singer) closes the live phone with
  4410 and drops its secret. docs/security/phone-rooms.md says why.

The server only relays. Text frames (JSON: WebRTC ``offer``/``answer``/``candidate``) and binary frames (audio chunks,
the WebSocket fallback when WebRTC cannot connect) from the phone go to the player, and text frames from the player
go to the phone; the player's ``stall`` and ``recovered`` are also counted in the log.
It tells each side when the other joins or leaves: ``{"type": "peer", "state": "joined"|"left"}``.
One phone per room: the first phone is given a resume secret (``{"type": "resume", "secret": ...}``, its first
message). A phone that joins while it is live is refused with 4423 unless it shows that secret (``&resume=``), and then
it replaces the old connection. A phone that has gone keeps its seat for ``PHONE_SEAT_GRACE_SECONDS``; after that any
scan may join and gets a new secret. Rooms live in memory
and end after ``PHONE_ROOM_HOURS``, or ``PHONE_IDLE_MINUTES`` with nobody in them; the room code is 8 characters and
each side has its own random token.
"""

import contextlib
import ipaddress
import json
import logging
import os
import secrets
import socket
import time
from collections import deque
from typing import Annotated, Literal
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

import rate_limit
from auth import require_host_or_key
from client_guards import address_key, is_cross_origin
from rate_limit import limit_by_address
from settings import get_settings

router = APIRouter()
logger = logging.getLogger("karaoke")
Role = Literal["player", "phone"]
CLOSE_BAD_TOKEN = 4401
CLOSE_NO_ROOM = 4404
CLOSE_REPLACED = 4409
CLOSE_RELEASED = 4410
CLOSE_TAKEN = 4423  # a phone is already in this room and this one did not show its resume secret
CLOSE_BAD_ORIGIN = 4403
CLOSE_TOO_BIG = 1009  # the standard code: message too big
CLOSE_RATE_LIMITED = 4429
CLOSE_BAD_MESSAGE = 4400
OTHER_SIDE: dict[Role, Role] = {"phone": "player", "player": "phone"}
SIGNALS: dict[Role, frozenset[str]] = {  # the JSON message types each side's page sends (frontend/js/phone.ts)
    "phone": frozenset({"offer", "answer", "candidate", "record"}),
    "player": frozenset({"offer", "answer", "candidate", "record-state", "stall", "recovered"}),
}


def _same_secret(shown: str, secret: str) -> bool:
    """Whether ``shown`` is ``secret``, compared in constant time."""
    return secrets.compare_digest(shown.encode(), secret.encode())


class Flood:
    """One connection's allowance: ``PHONE_MAX_MESSAGES_PER_SECOND`` frames and ``PHONE_MAX_BYTES_PER_SECOND`` bytes."""

    def __init__(self) -> None:
        settings = get_settings()
        self._max_messages = settings.phone_max_messages_per_second
        self._max_bytes = settings.phone_max_bytes_per_second
        self._seen: deque[tuple[float, int]] = deque()
        self._bytes = 0

    def allows(self, size: int) -> bool:
        now = time.monotonic()
        while self._seen and self._seen[0][0] <= now - 1:
            self._bytes -= self._seen.popleft()[1]
        if len(self._seen) >= self._max_messages or self._bytes + size > self._max_bytes:
            return False
        self._seen.append((now, size))
        self._bytes += size
        return True


class Room:
    def __init__(self, owner: str = "") -> None:
        self.owner = owner  # the address that opened it (``address_key``)
        self.code = secrets.token_urlsafe(6)
        self.tokens: dict[Role, str] = {"player": secrets.token_urlsafe(24), "phone": secrets.token_urlsafe(24)}
        self.sockets: dict[Role, WebSocket] = {}
        self.resume: str | None = None  # the secret of the phone that joined first; a reconnect shows it
        settings = get_settings()
        now = time.monotonic()
        self.expires = now + settings.phone_room_hours * 3600
        self.idle_seconds = settings.phone_idle_minutes * 60
        self.grace_seconds = settings.phone_seat_grace_seconds
        self.held_until = now  # until then the seat of a phone that left is its own
        self.opened = now
        self.last_active = now
        self.stalls = self.recoveries = 0  # how often the phone's media stopped, and moved again

    def alive(self) -> bool:
        """Not past its hours, and not idle: nobody in it for ``PHONE_IDLE_MINUTES``."""
        now = time.monotonic()
        return now < self.expires and (bool(self.sockets) or now - self.last_active < self.idle_seconds)

    def claim_phone(self, shown: str | None) -> str | None:
        """The resume secret for a phone joining now, or None when the seat is another phone's.

        A phone that shows the room's secret is the one it was given to (a reconnect) and keeps it. Any other phone is
        admitted only when no phone is connected and the last one's grace period is over, and is then the room's phone
        with a new secret.
        """
        resumed = shown is not None and self.resume is not None and _same_secret(shown, self.resume)
        if not resumed and ("phone" in self.sockets or time.monotonic() < self.held_until):
            return None
        if not resumed:
            self.resume = secrets.token_urlsafe(24)
        return self.resume

    def release_phone(self) -> WebSocket | None:
        """Free the room for a new singer: the live phone's connection (for the caller to close), and its secret goes."""
        self.resume = None
        self.held_until = time.monotonic()
        return self.sockets.pop("phone", None)

    def hold_seat(self) -> None:
        """The phone has left: keep its seat for a while, for it to come back to."""
        self.held_until = time.monotonic() + self.grace_seconds

    def touch(self) -> None:
        self.last_active = time.monotonic()

    def count_health(self, kind: str | None) -> None:
        """Log a stall or a recovery the player reports: counts only, nothing that says whose room it is."""
        if kind == "stall":
            self.stalls += 1
        elif kind == "recovered":
            self.recoveries += 1
        else:
            return
        word = "stalled" if kind == "stall" else "recovered"
        logger.info("phone link %s (stalls in this room: %d, recoveries: %d)", word, self.stalls, self.recoveries)

    def other(self, role: Role) -> WebSocket | None:
        return self.sockets.get(OTHER_SIDE[role])


class Rooms:
    def __init__(self) -> None:
        self._rooms: dict[str, Room] = {}

    def open(self, owner: str = "") -> Room:
        self._rooms = {room.code: room for room in self.open_rooms()}
        settings = get_settings()
        mine = [room for room in self._rooms.values() if room.owner == owner]
        # its own stalest goes, so it cannot push out other guests' rooms
        if len(mine) >= settings.phone_max_rooms_per_address:
            self._drop_stalest(mine)
        if len(self._rooms) >= settings.phone_max_rooms:
            self._drop_stalest(list(self._rooms.values()))
        room = Room(owner)
        self._rooms[room.code] = room
        return room

    def _drop_stalest(self, rooms: list[Room]) -> None:
        """End the room of ``rooms`` used longest ago, one with nobody connected before any that has someone in it."""
        del self._rooms[min(rooms, key=lambda room: (bool(room.sockets), room.last_active)).code]

    def open_rooms(self) -> list[Room]:
        return [room for room in self._rooms.values() if room.alive()]

    def get(self, code: str) -> Room | None:
        room = self._rooms.get(code)
        return room if room is not None and room.alive() else None


_rooms = Rooms()


def get_rooms() -> Rooms:
    return _rooms


def _in_container() -> bool:
    return os.path.exists("/.dockerenv")


def lan_address() -> str | None:
    """This machine's LAN address: the one its default route leaves from (a UDP "connect" sends nothing).

    Inside a container that is the container's own address, which phones cannot reach, so it is not used there:
    the host's address then comes from ``KARAOKE_HOST`` or from the address the player page was opened by.
    """
    if _in_container():
        return None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1: never routed, only picks the outgoing interface
            address = str(probe.getsockname()[0])
        except OSError:  # no network
            return None
    return None if ipaddress.ip_address(address).is_loopback else address


def _qr_svg(text: str) -> str:
    """An inline SVG QR code of ``text``: dark on white, with the quiet zone a scanner needs.

    It has a ``viewBox`` and no fixed size (segno's ``omitsize``), so the page's CSS scales it without cropping.
    """
    return segno.make(text, error="m").svg_inline(omitsize=True, dark="#111827", light="#ffffff")


class RemoteInfo(BaseModel):
    url: str
    https: bool
    qr_svg: str


class OpenRoom(BaseModel):
    room: str
    age_seconds: int
    expires_in_seconds: int
    player_connected: bool
    phone_connected: bool


class OpenRooms(BaseModel):
    rooms: list[OpenRoom]


class RoomInfo(BaseModel):
    room: str
    player_token: str
    join_url: str
    qr_svg: str


def _is_loopback(host: str | None) -> bool:
    if not host:
        return True
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _origin(request: Request) -> str:
    """The address phones should use, never ``localhost``.

    The host is ``KARAOKE_HOST`` when set; else the one the player page was reached by (behind Caddy, its forwarded
    host); else, when that is localhost, this machine's LAN address. With ``KARAOKE_HTTPS`` on, it is ``https`` on
    ``HTTPS_PORT``; otherwise the scheme and port are the page's own.
    """
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc)).split(",")[0].strip()
    parts = urlsplit(f"{proto}://{host}")
    settings = get_settings()
    name = settings.karaoke_host if not _is_loopback(settings.karaoke_host) else parts.hostname
    if _is_loopback(name):
        name = lan_address() or name
    port = parts.port
    if settings.https:
        proto, port = "https", settings.https_port
    shown = f"[{name}]" if name and ":" in name else name
    default = {"http": 80, "https": 443}[proto]
    return f"{proto}://{shown}" + (f":{port}" if port and port != default else "")


@router.post(
    "/api/v1/phone/rooms",
    status_code=201,
    dependencies=[Depends(limit_by_address("phone-rooms", lambda settings: settings.rate_limit_phone_rooms))],
)
async def open_room(request: Request) -> RoomInfo:
    room = get_rooms().open(address_key(request))
    join_url = f"{_origin(request)}/phone.html#room={room.code}&token={room.tokens['phone']}"
    return RoomInfo(room=room.code, player_token=room.tokens["player"], join_url=join_url, qr_svg=_qr_svg(join_url))


@router.get("/api/v1/phone/rooms", dependencies=[Depends(require_host_or_key)])
async def list_rooms() -> OpenRooms:
    """The live rooms, for a host or the API key (the MCP server): never a room's tokens or the resume secret."""
    now = time.monotonic()
    return OpenRooms(
        rooms=[
            OpenRoom(
                room=room.code,
                age_seconds=int(now - room.opened),
                expires_in_seconds=int(room.expires - now),
                player_connected="player" in room.sockets,
                phone_connected="phone" in room.sockets,
            )
            for room in get_rooms().open_rooms()
        ]
    )


@router.get("/api/v1/phone/remote")
async def remote_link(request: Request) -> RemoteInfo:
    """Where a guest's phone opens the remote, and a QR code of it for the TV to show.

    The QR code is made here, with the same segno the join link uses, rather than by a second encoder in the page.
    It carries a ``viewBox`` and no fixed size, so it scales to any screen without being cropped.
    """
    url = f"{_origin(request)}/remote.html"
    return RemoteInfo(url=url, https=url.startswith("https://"), qr_svg=_qr_svg(url))


async def _tell(socket: WebSocket | None, state: str) -> None:
    if socket is not None:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already gone: its own handler cleans up
            await socket.send_json({"type": "peer", "state": state})


async def _close(socket: WebSocket | None, code: int) -> None:
    """Close another connection of the room with ``code``, if there is one still open."""
    if socket is not None:
        with contextlib.suppress(RuntimeError):  # already closed
            await socket.close(code)


def _frame_size(text: str | None, data: bytes | None) -> int:
    """A frame's size in bytes (a text frame's characters can take several each)."""
    return len(text.encode()) if text is not None else len(data or b"")


def _size_refusal(size: int, max_frame: int, flood: Flood) -> int | None:
    """The close code for a frame of ``size`` bytes that is too big or one too many, else None."""
    if size > max_frame:
        return CLOSE_TOO_BIG
    return None if flood.allows(size) else CLOSE_RATE_LIMITED


def _signal_type(text: str, role: Role) -> str | None:
    """The ``type`` of ``text`` when it is a JSON object with one this side's page sends, else None."""
    try:
        message = json.loads(text)
    except ValueError:
        return None
    kind = message.get("type") if isinstance(message, dict) else None
    return kind if kind in SIGNALS[role] else None


async def _relay(room: Room, role: Role, websocket: WebSocket) -> None:
    """Forward frames to the other side until this one leaves. Only the phone sends audio (binary)."""
    flood = Flood()
    max_frame = get_settings().phone_max_frame_bytes
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        if not room.alive():
            await websocket.close(CLOSE_NO_ROOM)
            return
        room.touch()
        text, data = message.get("text"), message.get("bytes")
        refused = _size_refusal(_frame_size(text, data), max_frame, flood)
        if refused is not None:
            await websocket.close(refused)
            return
        target = room.other(role)
        if target is None:
            continue
        if text is not None:
            kind = _signal_type(text, role)
            if kind is None:
                await websocket.close(CLOSE_BAD_MESSAGE)
                return
            room.count_health(kind)
            await target.send_text(text)
        elif data is not None and role == "phone":
            await target.send_bytes(data)


def _admit(websocket: WebSocket, code: str, role: Role, token: str) -> Room | int:
    """The room this upgrade may join, or the close code that refuses it (checked cheapest and least revealing first)."""
    if is_cross_origin(websocket.headers):  # a page on another site; scripts and apps send no Origin
        return CLOSE_BAD_ORIGIN
    key = f"phone-join:{address_key(websocket)}"
    settings = get_settings()
    if rate_limit.windows.hit(key, settings.phone_join_attempts_per_window, settings.rate_limit_window_seconds) is not None:
        return CLOSE_RATE_LIMITED
    room = get_rooms().get(code)
    if room is None:
        return CLOSE_NO_ROOM
    if not _same_secret(token, room.tokens[role]):
        return CLOSE_BAD_TOKEN
    return room


# The refusals the pages explain (phone.ts): a browser sees a close code only on a socket that opened.
EXPLAINED = frozenset({CLOSE_BAD_TOKEN, CLOSE_NO_ROOM, CLOSE_TAKEN})


async def _turn_away(websocket: WebSocket, code: int) -> None:
    """Refuse the upgrade with ``code``: one the pages explain is accepted first, so the page hears it."""
    if code in EXPLAINED:
        await websocket.accept()
    await websocket.close(code)


@router.websocket("/api/v1/phone/rooms/{code}/ws")
async def room_socket(
    websocket: WebSocket,
    code: str,
    role: Annotated[Role, Query()],
    token: Annotated[str, Query()],
    resume: Annotated[str | None, Query()] = None,
    *,
    release: Annotated[bool, Query()] = False,
) -> None:
    room = _admit(websocket, code, role, token)
    if isinstance(room, int):
        await _turn_away(websocket, room)
        return
    secret = room.claim_phone(resume) if role == "phone" else None
    if role == "phone" and secret is None:  # a second scan while the first phone is live
        await _turn_away(websocket, CLOSE_TAKEN)
        return
    await websocket.accept()
    released = room.release_phone() if role == "player" and release else None  # a new singer's turn
    await _close(released, CLOSE_RELEASED)
    previous = room.sockets.get(role)
    room.sockets[role] = websocket
    await _close(previous, CLOSE_REPLACED)
    if secret is not None:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already gone: the handler below cleans up
            await websocket.send_json({"type": "resume", "secret": secret})
    other = room.other(role)
    if other is not None:  # both sides now know the other is here
        await _tell(other, "joined")
        await _tell(websocket, "joined")
    try:
        await _relay(room, role, websocket)
    except (WebSocketDisconnect, RuntimeError):
        pass  # a dropped connection is the usual way to leave
    finally:
        if room.sockets.get(role) is websocket:  # not when a reconnect already replaced it
            del room.sockets[role]
            room.touch()
            if role == "phone":
                room.hold_seat()
            await _tell(room.other(role), "left")
