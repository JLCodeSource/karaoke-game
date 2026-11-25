"""A phone as the microphone and camera: pairing and a relay between the player page and the phone page.

* ``POST /api/v1/phone/rooms``                   open a room: ``{room, player_token, join_url, qr_svg}``. The join URL
  carries the phone's token in its ``#`` fragment, so it never reaches a server log or a Referer header.
* ``WS   /api/v1/phone/rooms/{room}/ws``         ``?role=player|phone&token=...``; closes with 4401 for a wrong token
  and 4404 for an unknown or expired room.

The server only relays. Text frames (JSON: WebRTC ``offer``/``answer``/``candidate``) and binary frames (audio chunks,
the WebSocket fallback when WebRTC cannot connect) from the phone go to the player, and text frames from the player
go to the phone. It tells each side when the other joins or leaves: ``{"type": "peer", "state": "joined"|"left"}``.
One phone per room: a phone that joins again (a reconnect) replaces the old connection. Rooms live in memory and
expire after ``ROOM_HOURS``; the room code is 8 characters and each side has its own random token.
"""

import contextlib
import secrets
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

router = APIRouter()
ROOM_HOURS = 6
MAX_ROOMS = 200
MAX_FRAME_BYTES = 256 * 1024
CLOSE_BAD_TOKEN = 4401
CLOSE_NO_ROOM = 4404
CLOSE_REPLACED = 4409
Role = Literal["player", "phone"]


class Room:
    def __init__(self) -> None:
        self.code = secrets.token_urlsafe(6)
        self.tokens: dict[Role, str] = {"player": secrets.token_urlsafe(24), "phone": secrets.token_urlsafe(24)}
        self.sockets: dict[Role, WebSocket] = {}
        self.expires = time.monotonic() + ROOM_HOURS * 3600

    def other(self, role: Role) -> WebSocket | None:
        return self.sockets.get("player" if role == "phone" else "phone")


class Rooms:
    def __init__(self) -> None:
        self._rooms: dict[str, Room] = {}

    def open(self) -> Room:
        now = time.monotonic()
        self._rooms = {code: room for code, room in self._rooms.items() if room.expires > now}
        if len(self._rooms) >= MAX_ROOMS:
            oldest = min(self._rooms.values(), key=lambda room: room.expires)
            del self._rooms[oldest.code]
        room = Room()
        self._rooms[room.code] = room
        return room

    def get(self, code: str) -> Room | None:
        room = self._rooms.get(code)
        return room if room is not None and room.expires > time.monotonic() else None


_rooms = Rooms()


def get_rooms() -> Rooms:
    return _rooms


def lan_address() -> str | None:
    """This machine's LAN address, or None when it cannot be found."""
    return None


class RoomInfo(BaseModel):
    room: str
    player_token: str
    join_url: str
    qr_svg: str


def _origin(request: Request) -> str:
    """The address phones should use: what the player page was reached by (behind Caddy, its forwarded host)."""
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc)).split(",")[0].strip()
    parts = urlsplit(f"{proto}://{host}")
    return f"{parts.scheme}://{parts.netloc}"


@router.post("/api/v1/phone/rooms", status_code=201)
async def open_room(request: Request) -> RoomInfo:
    room = get_rooms().open()
    join_url = f"{_origin(request)}/phone.html#room={room.code}&token={room.tokens['phone']}"
    qr = segno.make(join_url, error="m").svg_inline(scale=4, dark="#111827", light="#ffffff")
    return RoomInfo(room=room.code, player_token=room.tokens["player"], join_url=join_url, qr_svg=qr)


async def _tell(socket: WebSocket | None, state: str) -> None:
    if socket is not None:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already gone: its own handler cleans up
            await socket.send_json({"type": "peer", "state": state})


async def _relay(room: Room, role: Role, websocket: WebSocket) -> None:
    """Forward frames to the other side until this one leaves. Only the phone sends audio (binary)."""
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        target = room.other(role)
        text, data = message.get("text"), message.get("bytes")
        if target is None:
            continue
        if text is not None and len(text) <= MAX_FRAME_BYTES:
            await target.send_text(text)
        elif data is not None and role == "phone" and len(data) <= MAX_FRAME_BYTES:
            await target.send_bytes(data)


@router.websocket("/api/v1/phone/rooms/{code}/ws")
async def room_socket(websocket: WebSocket, code: str, role: Annotated[Role, Query()], token: Annotated[str, Query()]) -> None:
    room = get_rooms().get(code)
    if room is None:
        await websocket.close(CLOSE_NO_ROOM)
        return
    if not secrets.compare_digest(token.encode(), room.tokens[role].encode()):
        await websocket.close(CLOSE_BAD_TOKEN)
        return
    await websocket.accept()
    previous = room.sockets.get(role)
    room.sockets[role] = websocket
    if previous is not None:
        with contextlib.suppress(RuntimeError):  # already closed
            await previous.close(CLOSE_REPLACED)
    await _tell(room.other(role), "joined")
    await _tell(websocket if room.other(role) is not None else None, "joined")  # the other side was here first
    try:
        await _relay(room, role, websocket)
    except (WebSocketDisconnect, RuntimeError):
        pass  # a dropped connection is the usual way to leave
    finally:
        if room.sockets.get(role) is websocket:  # not when a reconnect already replaced it
            del room.sockets[role]
            await _tell(room.other(role), "left")
