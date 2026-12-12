"""A phone as the microphone and camera: pairing and a relay between the player page and the phone page.

* ``POST /api/v1/phone/rooms``                   open a room: ``{room, player_token, join_url, qr_svg}``. The join URL
  carries the phone's token in its ``#`` fragment, so it never reaches a server log or a Referer header.
* ``WS   /api/v1/phone/rooms/{room}/ws``         ``?role=player|phone&token=...[&resume=...][&release=1][&seats=n]``;
  closes with
  4401 for a wrong token, 4404 for an unknown or ended room, 4403 for a page on another site, 4423 for a second phone
  while the first is live, 4429 for too many joins or frames, 4400 for a frame its side does not send and 1009 for one
  that is too big. A player that joins with ``seats=n`` has at most that many seats
  in the room. One that joins with ``release=1`` (the TV's turn for a new singer) closes the live phone with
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
from urllib.parse import quote, urlsplit

import segno
from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

import rate_limit
from auth import require_host_or_key
from client_guards import address_key, is_cross_origin, same_origin
from players import Accounts, PlayerInfo
from players_routes import COOKIE
from queue_rules import clean_singers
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
SIGNALS: dict[Role, frozenset[str]] = {  # the JSON message types each side's page sends (frontend/js/phone.ts)
    "phone": frozenset({"offer", "answer", "candidate", "record", "seat"}),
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


JOINS = ("", "duet", "compete")  # how a phone joins a turn already playing
MAX_SINGERS = 2  # phones with their mic on at once (frontend/js/room-client.ts)


def _clean_name(name: str) -> str:
    """A singer's name as the queue keeps it ("" for none)."""
    return next(iter(clean_singers([name])), "")


class Seat:
    """One phone's place in a room: its connection while it has one, and the secret it shows to take it again."""

    def __init__(self) -> None:
        self.held_until = 0.0  # until then a phone that left keeps this seat
        self.id = secrets.token_urlsafe(6)
        self.resume = secrets.token_urlsafe(24)
        self.name = ""  # the signed-in player's, else what the phone calls itself
        self.account = False  # the name is a signed-in player's
        self.mic = False
        self.video = False
        self.join = ""  # "duet" or "compete" for a phone that joined a turn already playing, else ""

    def info(self) -> dict[str, object]:
        """What the player and its own phone hear of the seat."""
        return {
            "id": self.id,
            "name": self.name,
            "account": self.account,
            "mic": self.mic,
            "video": self.video,
            "join": self.join,
        }

    def sign_in(self, player: PlayerInfo | None) -> None:
        """Sing under this player's account, or (None) stop doing so and keep the name only as a guest's."""
        if player is not None:
            self.name = player.name
        elif self.account:
            self.name = ""
        self.account = player is not None


class Room:
    def __init__(self, owner: str = "") -> None:
        self.owner = owner  # the address that opened it (``address_key``)
        self.code = secrets.token_urlsafe(6)
        self.tokens: dict[Role, str] = {"player": secrets.token_urlsafe(24), "phone": secrets.token_urlsafe(24)}
        self.sockets: dict[str, WebSocket] = {}  # "player", and each live phone by its seat's id
        self.seats: dict[str, Seat] = {}  # by id, in the order the phones first joined
        settings = get_settings()
        now = time.monotonic()
        self.expires = now + settings.phone_room_hours * 3600
        self.idle_seconds = settings.phone_idle_minutes * 60
        self.max_seats = settings.phone_max_seats
        self.grace_seconds = settings.phone_seat_grace_seconds
        self.opened = now
        self.last_active = now
        self.stalls = self.recoveries = 0  # how often the phone's media stopped, and moved again

    def alive(self) -> bool:
        """Not past its hours, and not idle: nobody in it for ``PHONE_IDLE_MINUTES``."""
        now = time.monotonic()
        return now < self.expires and (bool(self.sockets) or now - self.last_active < self.idle_seconds)

    def claim_seat(self, shown: str | None) -> Seat | None:
        """The seat for a phone joining now, or None when every seat is another phone's.

        A phone that shows a seat's secret is the one it was given to (a reconnect) and takes it again. Any other phone
        gets a new seat while the room has one free: a full room makes way only by dropping a phone that has gone.
        """
        if shown is not None:
            for seat in self.seats.values():
                if _same_secret(shown, seat.resume):
                    seat.mic = seat.mic and self.mic_free(seat)  # another may have taken its place at the mic
                    self.hold_seat(seat)
                    return seat
        if len(self.seats) >= self.max_seats:
            gone = next((seat.id for seat in self.seats.values() if not self.taken(seat)), None)
            if gone is None:
                return None
            del self.seats[gone]
        seat = Seat()
        seat.mic = self.mic_free()
        self.hold_seat(seat)
        self.seats[seat.id] = seat
        return seat

    def mic_free(self, asking: Seat | None = None) -> bool:
        """Whether fewer than ``MAX_SINGERS`` seats other than ``asking`` have their mic on."""
        return sum(seat.mic for seat in self.seats.values() if seat is not asking and self.taken(seat)) < MAX_SINGERS

    def change_seat(self, seat: Seat, message: dict[str, object]) -> str | None:
        """Apply a phone's ``seat`` message; why part of it was refused, else None. TypeError for a wrong shape."""
        mic, video, name = message.get("mic", seat.mic), message.get("video", seat.video), message.get("name", seat.name)
        join = message.get("join", seat.join)
        if not (isinstance(mic, bool) and isinstance(video, bool) and isinstance(name, str) and join in JOINS):
            msg = "mic and video are true or false, a name is text, join is duet, compete or empty"
            raise TypeError(msg)
        refused = "mics-full" if mic and not seat.mic and not self.mic_free(seat) else None
        seat.mic = mic and refused is None
        seat.video = video
        seat.join = str(join)
        if not seat.account:
            seat.name = _clean_name(name)
        return refused

    def release_phones(self) -> list[WebSocket]:
        """Free the room for a new singer: the live phones' connections (for the caller to close), and their seats go."""
        live = [self.sockets.pop(seat) for seat in self.seats if seat in self.sockets]
        self.seats.clear()
        return live

    def live_phones(self) -> list[tuple[Seat, WebSocket]]:
        return [(seat, self.sockets[seat.id]) for seat in self.seats.values() if seat.id in self.sockets]

    def hold_seat(self, seat: Seat) -> None:
        """Its phone has left (or is still on its way in): keep the seat, and its mic, for a while."""
        seat.held_until = time.monotonic() + self.grace_seconds

    def taken(self, seat: Seat) -> bool:
        """Whether the seat is still its phone's: connected, or held for it to come back to."""
        return seat.id in self.sockets or time.monotonic() < seat.held_until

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


def _join_url(request: Request, room: Room) -> str:
    """The phone page's link into ``room``; all of it after the ``#``, so no server log sees the token."""
    return f"{_origin(request)}/phone.html#room={room.code}&token={room.tokens['phone']}"


@router.post(
    "/api/v1/phone/rooms",
    status_code=201,
    dependencies=[Depends(limit_by_address("phone-rooms", lambda settings: settings.rate_limit_phone_rooms))],
)
async def open_room(request: Request) -> RoomInfo:
    room = get_rooms().open(address_key(request))
    join_url = _join_url(request, room)
    return RoomInfo(room=room.code, player_token=room.tokens["player"], join_url=join_url, qr_svg=_qr_svg(join_url))


class JoinCodeRequest(BaseModel):
    token: str  # the room's player token: only its player makes its codes
    singer: str


class JoinCode(BaseModel):
    join_url: str
    qr_svg: str


@router.post("/api/v1/phone/rooms/{code}/join-code", dependencies=[Depends(same_origin)])
async def join_code(code: str, wanted: JoinCodeRequest, request: Request) -> JoinCode:
    """The room's join link with a singer's name to fill in on the phone's sign-in box. It carries no credential: the
    person still proves who they are on their own phone."""
    room = get_rooms().get(code)
    if room is None:
        raise HTTPException(404, "No such room")
    if not _same_secret(wanted.token, room.tokens["player"]):
        raise HTTPException(401, "Not this room's player")
    singer = _clean_name(wanted.singer)
    if not singer:
        raise HTTPException(422, "A code needs a name")
    join_url = f"{_join_url(request, room)}&singer={quote(singer, safe='')}"
    return JoinCode(join_url=join_url, qr_svg=_qr_svg(join_url))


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
                phone_connected=bool(room.live_phones()),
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


async def _send(socket: WebSocket | None, message: dict[str, object]) -> None:
    if socket is not None:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already gone: its own handler cleans up
            await socket.send_json(message)


async def _tell(socket: WebSocket | None, state: str, seat: Seat | None = None) -> None:
    """Say that the other side is here or has left; the player also hears which seat."""
    await _send(socket, {"type": "peer", "state": state, **({"seat": seat.info()} if seat else {})})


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


def _signal(text: str, role: Role) -> dict[str, object] | None:
    """The message in ``text`` when it is a JSON object whose ``type`` is one this side's page sends, else None."""
    try:
        message = json.loads(text)
    except ValueError:
        return None
    return message if isinstance(message, dict) and message.get("type") in SIGNALS[role] else None


def _targets(room: Room, seat: Seat | None, message: dict[str, object]) -> list[WebSocket]:
    """Who hears ``message``, from the phone in ``seat`` or (None) from the player.

    A phone's goes to the player, marked with its seat. The player's goes to the phone whose seat it names (the mark
    comes off), or to every phone when it names none.
    """
    if seat is not None:
        message["seat"] = seat.id
        player = room.sockets.get("player")
        return [player] if player is not None else []
    named = message.pop("seat", None)
    return [theirs for phone, theirs in room.live_phones() if named is None or named == phone.id]


async def _change_seat(room: Room, seat: Seat, message: dict[str, object]) -> int | None:
    """A phone asks for its mic, camera or name: tell it and the player how its seat stands now."""
    try:
        refused = room.change_seat(seat, message)
    except TypeError:
        return CLOSE_BAD_MESSAGE
    changed: dict[str, object] = {"type": "seat", "seat": seat.info()}
    await _send(room.sockets.get(seat.id), {**changed, **({"refused": refused} if refused else {})})
    await _send(room.sockets.get("player"), changed)
    return None


async def _relay(room: Room, seat: Seat | None, websocket: WebSocket) -> None:
    """Forward frames to the other side until this one leaves. Only a phone (``seat``) sends audio (binary)."""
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
        refused = await _forward(room, seat, text, data)
        if refused is not None:
            await websocket.close(refused)
            return


async def _forward(room: Room, seat: Seat | None, text: str | None, data: bytes | None) -> int | None:
    """Send a frame from ``seat``'s phone, or (None) the player, to the other side; the close code that refuses it."""
    player = room.sockets.get("player")
    if text is not None:
        signal = _signal(text, "player" if seat is None else "phone")
        if signal is None:
            return CLOSE_BAD_MESSAGE
        if seat is None:
            room.count_health(str(signal["type"]))
        elif signal["type"] == "seat":
            return await _change_seat(room, seat, signal)
        for target in _targets(room, seat, signal):
            await _send(target, signal)
    elif data is not None and seat is not None and player is not None:
        await player.send_bytes(data)
    return None


async def _signed_in(websocket: WebSocket) -> PlayerInfo | None:
    """The player signed in on this phone, from its session cookie: a phone cannot claim an account any other way.
    A waiting or reset account is a guest, as on the other open routes."""
    accounts: Accounts | None = getattr(websocket.app.state, "accounts", None)
    player = await accounts.player_for(websocket.cookies.get(COOKIE)) if accounts is not None else None
    return None if player is None or player.held_back else player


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
    seats: Annotated[int | None, Query(ge=1)] = None,
) -> None:
    room = _admit(websocket, code, role, token)
    if isinstance(room, int):
        await _turn_away(websocket, room)
        return
    seat = None
    if role == "phone":
        seat = room.claim_seat(resume)
        if seat is None:  # every seat is another phone's
            await _turn_away(websocket, CLOSE_TAKEN)
            return
        seat.sign_in(await _signed_in(websocket))
    await websocket.accept()
    if role == "player":
        await _take_player(room, release=release, seats=seats)
    await _serve(room, seat, websocket)


async def _take_player(room: Room, *, release: bool, seats: int | None) -> None:
    """What a joining player says about the room's phones."""
    limit = get_settings().phone_max_seats
    room.max_seats = limit if seats is None else min(seats, limit)  # one with fewer calls to give says how many
    if release:  # a new singer's turn
        for released in room.release_phones():
            await _close(released, CLOSE_RELEASED)


async def _greet(room: Room, seat: Seat | None, websocket: WebSocket) -> None:
    """Tell a phone its secret and seat, then each side that the other is here."""
    player = room.sockets.get("player")
    if seat is not None:
        await _send(websocket, {"type": "resume", "secret": seat.resume, "seat": seat.info()})
        if player is not None:
            await _tell(player, "joined", seat)
            await _tell(websocket, "joined")
        return
    for phone, theirs in room.live_phones():
        await _tell(theirs, "joined")
        await _tell(websocket, "joined", phone)


async def _serve(room: Room, seat: Seat | None, websocket: WebSocket) -> None:
    """Hold the connection in its place (the player's, or the phone's seat) and relay for it until it goes."""
    place = "player" if seat is None else seat.id
    previous = room.sockets.get(place)
    room.sockets[place] = websocket
    await _close(previous, CLOSE_REPLACED)
    await _greet(room, seat, websocket)
    try:
        await _relay(room, seat, websocket)
    except (WebSocketDisconnect, RuntimeError):
        pass  # a dropped connection is the usual way to leave
    finally:
        if room.sockets.get(place) is websocket:  # not when a reconnect already replaced it
            del room.sockets[place]
            room.touch()
            if seat is None:
                for _, theirs in room.live_phones():
                    await _tell(theirs, "left")
            else:
                room.hold_seat(seat)
                await _tell(room.sockets.get("player"), "left", seat)
