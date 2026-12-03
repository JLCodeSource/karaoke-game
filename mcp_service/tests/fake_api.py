"""A fake of the game's HTTP API: canned answers per path, and a record of every request the server made."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from fastmcp import Client
from fastmcp.client.client import CallToolResult
from fastmcp.client.transports import FastMCPTransport
from mcp.types import TextContent

from server import build_server

API_KEY = "test-api-key-not-a-secret"
BASE_URL = "http://karaoke.test"


@dataclass
class FakeApi:
    """Answers ``GET path`` with the JSON (and headers) set in ``routes``; anything else is a 404."""

    routes: dict[str, tuple[int, object, dict[str, str]]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    down: bool = False  # True: every request fails to connect, as when the API is not running
    songs: list[dict[str, object]] | None = None  # set by catalog(): GET /api/v1/songs pages through these

    def catalog(self, songs: list[dict[str, object]]) -> None:
        """Serve these songs from GET /api/v1/songs as the API pages and filters them: limit, offset, status and
        X-Total-Count."""
        self.songs = songs

    def answer(self, path: str, body: object, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self.routes[path] = (status, body, headers or {})

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            message = "All connection attempts failed"  # httpx's own words when nothing listens
            raise httpx.ConnectError(message, request=request)
        if self.songs is not None and request.url.path == "/api/v1/songs":
            offset, limit = int(request.url.params.get("offset", "0")), int(request.url.params.get("limit", "200"))
            wanted = request.url.params.get("status")  # the API's status filter
            songs = [song for song in self.songs if wanted is None or song.get("status") == wanted]
            return httpx.Response(200, json=songs[offset : offset + limit], headers={"X-Total-Count": str(len(songs))})
        status, body, headers = self.routes.get(request.url.path, (404, {"detail": "Not Found"}, {}))
        return httpx.Response(
            status, content=json.dumps(body).encode(), headers={"content-type": "application/json", **headers}
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=BASE_URL, headers={"X-API-Key": API_KEY}, transport=httpx.MockTransport(self.handle))


FastMCPClient = Client[FastMCPTransport]


@asynccontextmanager
async def connect(api: FakeApi, scopes: frozenset[str] = frozenset()) -> AsyncIterator[FastMCPClient]:
    """An MCP client talking to the server in memory, the server talking to ``api``, with these action ``scopes``."""
    async with api.client() as http, Client(build_server(http, scopes)) as client:
        yield client


def text_of(result: CallToolResult) -> str:
    """The text a tool answered with (an error's message)."""
    [content] = result.content
    assert isinstance(content, TextContent)
    return content.text
