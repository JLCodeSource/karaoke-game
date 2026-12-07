"""Refuse oversized request bodies (413) before the route or the multipart parser sees them.

Starlette's multipart parser spools every file part to a temp file before the route's own caps run, so the caps have to
sit in front of it. A request that declares a Content-Length over its cap is refused without reading a byte; one that
declares less, or is chunked, is cut off as soon as the bytes read pass the cap.
"""

import re
from collections.abc import Callable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from settings import Settings, get_settings

MIB = 1024 * 1024
DEFAULT_CAP = 1 * MIB  # JSON bodies and anything not listed below
# manifest (64 KiB), lyrics (1 MiB) and framing beside the three audio parts; the cover is added on top
SONG_UPLOAD_EXTRA = 2 * MIB
ULTRASTAR_FRAMING = 64 * 1024  # the form's small fields and the multipart framing
MELODY_CAP = 4 * MIB  # PUT melody: up to 20,000 notes of JSON


def _song_cap(s: Settings) -> int:
    """Three audio parts (audio, vocals, accompaniment), the manifest and lyrics with their framing, and a cover."""
    return 3 * s.max_upload_bytes + SONG_UPLOAD_EXTRA + s.max_cover_bytes


def _ultrastar_cap(s: Settings) -> int:
    """One audio file or one zip (each up to max_upload_bytes), the txt (under 1 MiB), the optional cover, the framing."""
    return s.max_upload_bytes + MIB + s.max_cover_bytes + ULTRASTAR_FRAMING


# Each route with a cap of its own: method, path pattern (matched whole), and its cap from the settings.
_CAPS: tuple[tuple[str, re.Pattern[str], Callable[[Settings], int]], ...] = (
    ("POST", re.compile(r"/api/v1/songs"), _song_cap),
    ("POST", re.compile(r"/api/v1/songs/ultrastar"), _ultrastar_cap),
    ("POST", re.compile(r"/api/v1/recordings|/api/v1/queue/[^/]+/recording"), lambda s: s.max_upload_bytes),
    ("POST", re.compile(r"/api/v1/debug/pitch-traces"), lambda s: s.pitch_trace_max_bytes),
    ("PUT", re.compile(r"/api/v1/songs/[^/]+/melody"), lambda _: MELODY_CAP),
)


def body_cap(method: str, path: str) -> int:
    """The most bytes a request body may have for this route."""
    path = path.rstrip("/")
    for route_method, pattern, cap in _CAPS:
        if method == route_method and pattern.fullmatch(path):
            return cap(get_settings())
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
