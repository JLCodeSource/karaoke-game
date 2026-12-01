"""An in-memory stand-in for the game's HTTP API, as far as the batch runner uses it (docs/api.md).

``FakeKaraokeApi.handle`` answers an ``httpx.Request``: unit tests mount it as an ``httpx.MockTransport``, and
``serve`` puts it behind a real local HTTP server for the test that kills the runner process.

Processing is simulated per (title, option): ``plan`` lists what happens each time that option is queued
("complete", "empty" for finishing without stems, "stuck" for never finishing, "fail" for an error), and the
last entry repeats. A job takes ``polls_to_finish`` status requests to finish.
"""

import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

API_KEY = "test-key"


@dataclass
class FakeSong:
    song_id: str
    title: str
    ref: str
    status: str = "queued"
    error: str | None = None
    stems: list[str] = field(default_factory=list)
    active: str | None = None
    job: str | None = None  # the option being made now
    outcome: str = "complete"
    polls_left: int = 0


class FakeKaraokeApi:
    def __init__(self, polls_to_finish: int = 1) -> None:
        self.polls_to_finish = polls_to_finish
        self.songs: dict[str, FakeSong] = {}
        self.plan: dict[tuple[str, str], list[str]] = {}
        self.rejected_titles: set[str] = set()
        self.unreachable = False  # answer 503 to everything
        self.covers: dict[str, bytes] = {}  # title -> the cover part sent with its ingest
        self.calls: list[tuple[str, ...]] = []  # ("ingest" | "reprocess" | "activate", title, option)

    def outcome_for(self, title: str, option: str) -> str:
        plan = self.plan.get((title, option), ["complete"])
        return plan.pop(0) if len(plan) > 1 else plan[0]

    def queue(self, song: FakeSong, option: str) -> None:
        song.status = "queued"
        song.error = None
        song.job = option
        song.outcome = self.outcome_for(song.title, option)
        song.polls_left = self.polls_to_finish

    def release(self, title: str) -> None:
        """Finish a stuck job of the song called ``title`` as if it had just completed."""
        for song in self.songs.values():
            if song.title == title and song.job is not None:
                song.outcome, song.polls_left = "complete", 0

    def advance(self, song: FakeSong) -> None:
        if song.job is None:
            return
        if song.outcome == "stuck":
            song.status = "processing"
            return
        song.polls_left -= 1
        if song.polls_left > 0:
            song.status = "processing"
        elif song.outcome == "fail":
            song.status, song.error, song.job = "failed", f"separation of {song.job} failed", None
        else:
            song.status, song.active = "completed", song.job
            if song.job not in song.stems and song.outcome != "empty":
                song.stems.append(song.job)
            song.job = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.unreachable:
            return httpx.Response(503, text="broker unreachable")
        path = request.url.path
        if request.method != "GET" and request.headers.get("x-api-key") != API_KEY:
            return httpx.Response(401, text="bad key")
        if request.method == "POST" and path == "/api/v1/songs":
            return self.ingest(request)
        if request.method == "GET" and path == "/api/v1/songs":
            ref = request.url.params.get("source_ref")
            return httpx.Response(200, json=[self.summary(s) for s in self.songs.values() if s.ref == ref])
        found = re.fullmatch(r"/(?:api/v1/)?songs/([^/]+)/(status|stems/active|stems|reprocess)", path)
        song = self.songs.get(found.group(1)) if found else None
        if found is None or song is None:
            return httpx.Response(404, text="Song not found")
        if found.group(2) == "reprocess":
            option = json.loads(request.content)["quality"]
            self.calls.append(("reprocess", song.title, option))
            self.queue(song, option)
            return httpx.Response(202, json=self.summary(song))
        if found.group(2) == "stems/active":
            return self.activate(request, song)
        if found.group(2) == "stems":
            return httpx.Response(200, json={"active": song.active, "options": song.stems})
        self.advance(song)
        return httpx.Response(
            200, json={"song_id": song.song_id, "status": song.status, "progress": 0, "stages": {}, "error": song.error}
        )

    def activate(self, request: httpx.Request, song: FakeSong) -> httpx.Response:
        """PUT stems/active: 409 for an option the song has no stems for, else it becomes the active one."""
        if request.method != "PUT":
            return httpx.Response(405, text="Method Not Allowed")
        option = json.loads(request.content)["option"]
        if option not in song.stems:
            return httpx.Response(409, text=f"The song has no stems made with {option!r}")
        self.calls.append(("activate", song.title, option))
        song.active = option
        return httpx.Response(202, json={"song_id": song.song_id, "status": "queued", "command": "extract_melody"})

    def ingest(self, request: httpx.Request) -> httpx.Response:
        parts = BytesParser().parsebytes(
            b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + request.content
        )
        fields: dict[str, bytes] = {}
        for part in parts.walk():
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes):
                fields[str(part.get_param("name", header="content-disposition"))] = payload
        manifest = json.loads(fields["manifest"])
        ref = fields.get("source_ref", b"").decode()
        if manifest["title"] in self.rejected_titles:
            return httpx.Response(422, text="invalid manifest")
        for song in self.songs.values():
            if song.ref == ref:
                return httpx.Response(200, json={**self.summary(song), "existing": True})
        song = FakeSong(song_id=f"id-{len(self.songs) + 1}", title=manifest["title"], ref=ref)
        self.songs[song.song_id] = song
        if "cover" in fields:
            self.covers[song.title] = fields["cover"]
        self.calls.append(("ingest", song.title, manifest["quality"]))
        self.queue(song, manifest["quality"])
        return httpx.Response(201, json={**self.summary(song), "existing": False})

    @staticmethod
    def summary(song: FakeSong) -> dict[str, object]:
        return {"song_id": song.song_id, "title": song.title, "status": song.status, "source_ref": song.ref}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


@contextmanager
def serve(api: FakeKaraokeApi) -> Iterator[str]:
    """Run ``api`` behind a real HTTP server on a free local port; yields its base URL."""
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def respond(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            request = httpx.Request(
                self.command,
                f"http://localhost{self.path}",
                headers=dict(self.headers.items()),
                content=self.rfile.read(length),
            )
            with lock:
                answer = api.handle(request)
            self.send_response(answer.status_code)
            self.send_header("content-length", str(len(answer.content)))
            self.end_headers()
            self.wfile.write(answer.content)

        do_GET = do_POST = do_PUT = respond

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 (the base class's signature)
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
