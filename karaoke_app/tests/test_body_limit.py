"""Request bodies have a cap per route, enforced before the route or the multipart parser reads them."""

import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient
from starlette import formparsers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from body_limit import BodyLimitMiddleware, body_cap
from main import app as real_app

MIB = 1024 * 1024
COVER = 10 * MIB  # MAX_COVER_BYTES, the optional cover part of a song upload
CHUNK = 64 * 1024
SONGS = ("POST", "/api/v1/songs")
ULTRASTAR = ("POST", "/api/v1/songs/ultrastar")
RECORDINGS = ("POST", "/api/v1/recordings")
TURN_VIDEO = ("POST", "/api/v1/queue/abc/recording")  # a turn's video, sent by the host's TV
PITCH = ("POST", "/api/v1/debug/pitch-traces")
MELODY = ("PUT", "/api/v1/songs/abc/melody")
OTHER = ("POST", "/api/v1/queue")
SYSTEM_TEMP = Path(tempfile.gettempdir())  # shared with every other process on the machine


@pytest.fixture
def own_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temp folder only this test writes to: anything spooled lands here, so any file in it is ours."""
    folder = tmp_path / "spool"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture(autouse=True)
def small_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "2")
    monkeypatch.setenv("PITCH_TRACE_MAX_BYTES", "5000")


EXPECTED_CAPS = [
    (SONGS, 3 * 2 * MIB + 2 * MIB + COVER),
    (ULTRASTAR, 2 * MIB + MIB + COVER + 64 * 1024),  # audio or archive, the txt, the cover and framing
    (RECORDINGS, 2 * MIB),
    (TURN_VIDEO, 2 * MIB),
    (PITCH, 5000),
    (MELODY, 4 * MIB),
    (OTHER, 1 * MIB),
    (("GET", "/api/v1/songs"), 1 * MIB),
    (("POST", "/api/v1/songs/abc/lyrics"), 1 * MIB),
]


@pytest.mark.parametrize(("route", "cap"), EXPECTED_CAPS)
def test_each_route_has_its_cap(route: tuple[str, str], cap: int) -> None:
    assert body_cap(*route) == cap


def test_the_song_upload_cap_follows_the_cover_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_COVER_BYTES", str(3 * MIB))
    assert body_cap(*SONGS) == 3 * 2 * MIB + 2 * MIB + 3 * MIB


class Drive:
    """One request sent straight to an ASGI app, with the body in chunks and what the app did about it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.status = 0
        self.chunks_read = 0

    async def send(
        self, route: tuple[str, str], chunks: list[bytes], *, content_length: int | None, content_type: bytes = b"text/plain"
    ) -> int:
        method, path = route
        headers = [(b"content-type", content_type)]
        if content_length is not None:
            headers.append((b"content-length", str(content_length).encode()))
        scope: Scope = {"type": "http", "method": method, "path": path, "headers": headers, "query_string": b""}
        pending = list(chunks)

        async def receive() -> Message:
            if not pending:
                return {"type": "http.disconnect"}
            self.chunks_read += 1
            return {"type": "http.request", "body": pending.pop(0), "more_body": bool(pending)}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                self.status = message["status"]

        await self.app(scope, receive, send)
        return self.status


def drain_app(calls: list[str]) -> ASGIApp:
    async def app(_scope: Scope, receive: Receive, send: Send) -> None:
        calls.append("route")
        more = True
        while more:
            more = (await receive()).get("more_body", False)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    return app


def chunked(body: bytes) -> list[bytes]:
    return [body[at : at + CHUNK] for at in range(0, len(body), CHUNK)]


def pieces(size: int) -> list[bytes]:
    return chunked(b"x" * size)


@pytest.mark.parametrize(("route", "cap"), EXPECTED_CAPS)
@pytest.mark.asyncio
async def test_a_declared_length_over_the_cap_is_refused_before_the_route_runs(route: tuple[str, str], cap: int) -> None:
    calls: list[str] = []
    drive = Drive(BodyLimitMiddleware(drain_app(calls)))
    assert await drive.send(route, pieces(cap + 1), content_length=cap + 1) == 413
    assert calls == []
    assert drive.chunks_read == 0


@pytest.mark.parametrize(("route", "cap"), EXPECTED_CAPS)
@pytest.mark.asyncio
async def test_a_body_just_under_the_cap_gets_through_declared_or_chunked(route: tuple[str, str], cap: int) -> None:
    for declared in (cap, None):
        calls: list[str] = []
        drive = Drive(BodyLimitMiddleware(drain_app(calls)))
        assert await drive.send(route, pieces(cap), content_length=declared) == 200
        assert calls == ["route"]


@pytest.mark.parametrize(("route", "cap"), EXPECTED_CAPS)
@pytest.mark.asyncio
async def test_a_chunked_body_is_cut_off_with_413_when_it_passes_the_cap(route: tuple[str, str], cap: int) -> None:
    calls: list[str] = []
    drive = Drive(BodyLimitMiddleware(drain_app(calls)))
    chunks = pieces(cap + 10 * CHUNK)
    assert await drive.send(route, chunks, content_length=None) == 413
    assert drive.chunks_read <= cap // CHUNK + 1  # stopped at the first chunk past the cap, not at the end of the body


@pytest.mark.asyncio
async def test_a_lying_content_length_cannot_get_a_bigger_body_through() -> None:
    drive = Drive(BodyLimitMiddleware(drain_app([])))
    assert await drive.send(OTHER, pieces(2 * MIB), content_length=10) == 413


class SpoolCounter:
    """Stands in for SpooledTemporaryFile in the multipart parser, counting files opened and bytes written."""

    def __init__(self) -> None:
        self.opened = 0
        self.written = 0

    def __call__(self, max_size: int) -> tempfile.SpooledTemporaryFile[bytes]:
        counter = self
        counter.opened += 1

        class Spool(tempfile.SpooledTemporaryFile):  # type: ignore[type-arg]
            def write(self, data: bytes) -> int:  # type: ignore[override]
                counter.written += len(data)
                return super().write(data)

        return Spool(max_size=max_size)


def multipart_body(size: int) -> tuple[bytes, bytes]:
    boundary = b"testboundary"
    head = b'--testboundary\r\nContent-Disposition: form-data; name="audio"; filename="a.mp3"\r\n\r\n'
    body = head + b"x" * size + b"\r\n--testboundary--\r\n"
    return body, b"multipart/form-data; boundary=" + boundary


def form_app() -> ASGIApp:
    inner = FastAPI()

    @inner.post("/api/v1/songs")
    async def songs(request: Request) -> PlainTextResponse:
        await request.form()
        return PlainTextResponse("parsed")

    return BodyLimitMiddleware(inner)


@pytest.mark.asyncio
async def test_a_declared_oversize_upload_reaches_no_multipart_parser_and_no_temp_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spool = SpoolCounter()
    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", spool)
    cap = body_cap(*SONGS)
    body, content_type = multipart_body(cap)  # a little over the cap with the part headers
    assert (
        await Drive(form_app()).send(
            SONGS,
            chunked(body),
            content_length=len(body),
            content_type=content_type,
        )
        == 413
    )
    assert spool.opened == 0


async def send_chunked_oversize_upload(monkeypatch: pytest.MonkeyPatch) -> tuple[int, SpoolCounter]:
    """Send a chunked upload of twice the cap through the real multipart parser; return the status and the spool."""
    spool = SpoolCounter()
    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", spool)
    body, content_type = multipart_body(body_cap(*SONGS) * 2)
    status = await Drive(form_app()).send(SONGS, chunked(body), content_length=None, content_type=content_type)
    return status, spool


@pytest.mark.asyncio
async def test_a_chunked_oversize_upload_is_cut_off_at_the_cap_and_leaves_no_temp_file(
    monkeypatch: pytest.MonkeyPatch,
    own_temp: Path,
) -> None:
    status, spool = await send_chunked_oversize_upload(monkeypatch)
    assert status == 413
    assert spool.written <= body_cap(*SONGS)  # the parser was never fed more than the cap
    assert list(own_temp.iterdir()) == []  # and nothing it spooled is left behind


@pytest.mark.asyncio
async def test_a_stray_file_in_the_system_temp_folder_does_not_fail_the_no_temp_file_check(
    monkeypatch: pytest.MonkeyPatch,
    own_temp: Path,
) -> None:
    """Other processes write to /tmp while a run is going; only files this upload spooled may fail the check."""
    stray = SYSTEM_TEMP / f"body-limit-stray-{uuid.uuid4().hex}"
    try:
        stray.write_text("another process was here")  # lands mid-run, as another worker's temp file would
        status, _ = await send_chunked_oversize_upload(monkeypatch)
        assert status == 413
        assert list(own_temp.iterdir()) == []
        assert stray.exists()  # it really was in the shared folder the whole time
    finally:
        stray.unlink(missing_ok=True)


def test_the_real_app_refuses_an_oversize_declared_body_with_413() -> None:
    client = TestClient(real_app)
    response = client.post("/api/v1/queue", content=b"x" * (MIB + 1))
    assert response.status_code == 413


def test_the_real_app_turns_a_body_that_overruns_mid_stream_into_413() -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(40):
            yield b"x" * CHUNK  # 2.5 MiB with no Content-Length

    response = TestClient(real_app).post("/api/v1/queue", content=chunks())
    assert response.status_code == 413


class RouteBrokeError(Exception):
    pass


class ClientGoneError(Exception):
    pass


@pytest.mark.asyncio
async def test_an_error_in_the_app_is_not_swallowed_when_the_body_was_within_the_cap() -> None:
    async def failing(_scope: Scope, _receive: Receive, _send: Send) -> None:
        raise RouteBrokeError

    with pytest.raises(RouteBrokeError):
        await Drive(BodyLimitMiddleware(failing)).send(OTHER, [b"x"], content_length=1)


@pytest.mark.asyncio
async def test_non_http_scopes_pass_straight_through() -> None:
    seen: list[str] = []

    async def inner(scope: Scope, _receive: Receive, _send: Send) -> None:
        seen.append(scope["type"])

    async def receive() -> Message:
        return {"type": "lifespan.startup"}

    async def send(_message: Message) -> None:
        return None

    await BodyLimitMiddleware(inner)({"type": "websocket"}, receive, send)
    assert seen == ["websocket"]


@pytest.mark.asyncio
async def test_an_app_that_hangs_up_on_the_refusal_does_not_raise_or_answer_twice() -> None:
    statuses: list[int] = []

    async def inner(_scope: Scope, receive: Receive, send: Send) -> None:
        while (await receive())["type"] == "http.request":
            pass
        await send({"type": "http.response.start", "status": 400, "headers": []})
        raise ClientGoneError

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    async def receive() -> Message:
        return {"type": "http.request", "body": b"x" * (MIB + 1), "more_body": True}

    scope: Scope = {"type": "http", "method": "POST", "path": "/api/v1/queue", "headers": []}
    await BodyLimitMiddleware(inner)(scope, receive, send)
    assert statuses == [413]


async def overrun(inner: ASGIApp, *, first: Message | None = None) -> list[Message]:
    """Send a body that passes the default cap in one piece (after ``first``, if given); return what the client got."""
    sent: list[Message] = []
    queue = [first] if first else []

    async def send(message: Message) -> None:
        sent.append(message)

    async def receive() -> Message:
        return queue.pop(0) if queue else {"type": "http.request", "body": b"x" * (MIB + 1), "more_body": True}

    scope: Scope = {"type": "http", "method": "POST", "path": "/api/v1/queue", "headers": []}
    await BodyLimitMiddleware(inner)(scope, receive, send)
    return sent


@pytest.mark.asyncio
async def test_reading_again_after_the_refusal_sees_a_hang_up_not_more_body() -> None:
    seen: list[str] = []

    async def inner(_scope: Scope, receive: Receive, _send: Send) -> None:
        seen.extend([(await receive())["type"], (await receive())["type"]])

    await overrun(inner)
    assert seen == ["http.disconnect", "http.disconnect"]


@pytest.mark.asyncio
async def test_a_client_hang_up_before_the_cap_reaches_the_app() -> None:
    seen: list[str] = []

    async def inner(_scope: Scope, receive: Receive, _send: Send) -> None:
        seen.append((await receive())["type"])

    await overrun(inner, first={"type": "http.disconnect"})
    assert seen == ["http.disconnect"]


@pytest.mark.asyncio
async def test_an_app_that_already_began_its_response_is_not_given_a_second_one() -> None:
    async def inner(_scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await receive()
        await send({"type": "http.response.body", "body": b"ok"})

    sent = await overrun(inner)
    assert [m["status"] for m in sent if m["type"] == "http.response.start"] == [200]
