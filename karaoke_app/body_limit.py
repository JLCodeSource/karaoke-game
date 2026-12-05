"""Refuse oversized request bodies (413) before the route or the multipart parser sees them.

Starlette's multipart parser spools every file part to a temp file before the route's own caps run, so the caps have to
sit in front of it. A request that declares a Content-Length over its cap is refused without reading a byte; one that
declares less, or is chunked, is cut off as soon as the bytes read pass the cap.
"""

import re

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from settings import get_settings

MIB = 1024 * 1024
DEFAULT_CAP = 1 * MIB  # JSON bodies and anything not listed below
# manifest (64 KiB), lyrics (1 MiB) and framing beside the three audio parts; the cover is added on top
SONG_UPLOAD_EXTRA = 2 * MIB
MELODY_CAP = 4 * MIB  # PUT melody: up to 20,000 notes of JSON

_MELODY = re.compile(r"/api/v1/songs/[^/]+/melody")
_TURN_VIDEO = re.compile(r"/api/v1/queue/[^/]+/recording")


def body_cap(method: str, path: str) -> int:
    """The most bytes a request body may have for this route."""
    path = path.rstrip("/")
    settings = get_settings()
    if method == "POST" and path == "/api/v1/songs":
        return 3 * settings.max_upload_bytes + SONG_UPLOAD_EXTRA + settings.max_cover_bytes
    if method == "POST" and (path == "/api/v1/recordings" or _TURN_VIDEO.fullmatch(path)):
        return settings.max_upload_bytes
    if method == "POST" and path == "/api/v1/debug/pitch-traces":
        return settings.pitch_trace_max_bytes
    if method == "PUT" and _MELODY.fullmatch(path):
        return MELODY_CAP
    return DEFAULT_CAP


def too_large_response() -> JSONResponse:
    return JSONResponse({"detail": "Request body too large"}, status_code=413)


class _Request:
    """One request's body count. Past the cap it answers 413 itself and shows the app a client that hung up.

    (FastAPI turns an exception raised from ``receive`` into a 400, so the 413 is sent from here instead.)
    """

    def __init__(self, scope: Scope, receive: Receive, send: Send, cap: int) -> None:
        self.scope, self._receive, self._send, self.cap = scope, receive, send, cap
        self.read = 0
        self.started = False  # the app began its own response
        self.refused = False  # we answered 413: the app's output is dropped and its errors are expected

    async def receive(self) -> Message:
        if self.refused:
            return {"type": "http.disconnect"}
        message = await self._receive()
        if message["type"] == "http.request":
            self.read += len(message.get("body", b""))
            if self.read > self.cap:
                await self.refuse()
                return {"type": "http.disconnect"}
        return message

    async def send(self, message: Message) -> None:
        if self.refused:
            return
        self.started = self.started or message["type"] == "http.response.start"
        await self._send(message)

    async def refuse(self) -> None:
        self.refused = True
        if not self.started:
            await too_large_response()(self.scope, self._receive, self._send)


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = _Request(scope, receive, send, body_cap(scope["method"], scope["path"]))
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > request.cap:
            await request.refuse()
            return
        try:
            await self.app(scope, request.receive, request.send)
        except Exception:
            if not request.refused:
                raise  # the app's own failure; after a refusal the hang-up it saw is expected
