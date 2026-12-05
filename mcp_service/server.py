"""The MCP server: tools an AI assistant can call, each a thin call to the game's HTTP API (never the database)."""

import re
from collections.abc import Callable
from typing import Annotated, Any, Literal

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ResourceError, ToolError
from pydantic import Field

PAGE_SIZE = 200  # the most songs GET /api/v1/songs answers at once
READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}


def action_hints(*, destructive: bool, idempotent: bool, open_world: bool = False) -> dict[str, bool]:
    """MCP's hints for a tool that changes something in the game (``open_world``: it also asks outside services)."""
    return {"readOnlyHint": False, "destructiveHint": destructive, "idempotentHint": idempotent, "openWorldHint": open_world}


UUID_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")  # the game's song and turn ids
SongId = Annotated[str, Field(pattern=UUID_ID.pattern, description="the song's id")]  # the tools' argument
TurnId = Annotated[str, Field(pattern=UUID_ID.pattern, description="the turn's id, from the queue")]  # a UUID too


class NotASongIdError(ResourceError):
    def __init__(self) -> None:
        super().__init__("Not a song id")


class SongNotFoundError(ToolError):
    def __init__(self) -> None:
        super().__init__("Song not found")


class SongNotReadyError(ToolError):
    def __init__(self) -> None:
        super().__init__("The song is still being processed: song_status says how far it has got")


class ApiUnavailableError(ToolError):
    """The API can't serve this right now (503), for the reason it gives."""


class ApiKeyRefusedError(ToolError):
    def __init__(self) -> None:
        super().__init__("The karaoke API refused the API key: check KARAOKE_API_KEY")


class ApiFailedError(ToolError):
    """Any other failure: only its status, as the API's message and URL are not the assistant's business."""

    def __init__(self, status: int) -> None:
        super().__init__(f"The karaoke API failed (HTTP {status})")


class ApiUnreachableError(ToolError):
    def __init__(self) -> None:
        super().__init__("Can't reach the karaoke API: check KARAOKE_API_URL and that the game is running")


def song_path(template: str, song_id: str) -> str:
    """The API path ``template`` names for this song: only an id that is a song id gets into a path."""
    if not UUID_ID.match(song_id):
        raise NotASongIdError
    return template.format(song_id)


class ActionRefusedError(ToolError):
    """The route said no to an action (a missing song, a song not ready, a full queue): its own reason."""


def checked(response: httpx.Response) -> httpx.Response:
    """The response, when it succeeded; otherwise a tool error saying what failed."""
    if response.status_code == httpx.codes.SERVICE_UNAVAILABLE:
        raise ApiUnavailableError(str(response.json()["detail"]))
    if response.status_code in {httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN}:
        raise ApiKeyRefusedError
    if response.is_error:
        raise ApiFailedError(response.status_code)
    return response


class KaraokeApi:
    """Calls to the game's HTTP API, every failure a tool error that says what to check."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def send(
        self, path: str, params: dict[str, str | int] | None = None, *, method: str = "GET", body: object = None
    ) -> httpx.Response:
        """The request, whatever the answer; only a request that never got one is an error here."""
        try:
            return await self.client.request(method, path, params=params, json=body)
        except httpx.TransportError as err:
            raise ApiUnreachableError from err

    async def act(self, method: str, path: str, body: object = None) -> httpx.Response:
        """An action on the API: a refusal by the route (other than of the key) is a tool error with its reason."""
        response = await self.send(path, method=method, body=body)
        if response.is_client_error and response.status_code not in {httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN}:
            raise ActionRefusedError(str(response.json()["detail"]))
        return checked(response)

    async def get(self, path: str, params: dict[str, str | int] | None = None) -> httpx.Response:
        return checked(await self.send(path, params))

    async def songs_page(self, params: dict[str, str | int]) -> tuple[int, list[object]]:
        """One page of GET /api/v1/songs: how many songs match in all, and this page of them."""
        response = await self.get("/api/v1/songs", params=params)
        page: list[object] = response.json()
        return int(response.headers["X-Total-Count"]), page

    async def get_object(self, path: str, params: dict[str, str | int] | None = None) -> dict[str, object]:
        """A GET whose answer is a JSON object, passed on as the API answered it."""
        answer: dict[str, object] = (await self.get(path, params)).json()
        return answer

    async def queue(self) -> dict[str, object]:
        """The shared singing queue, as GET /api/v1/queue answers it."""
        return await self.get_object("/api/v1/queue")

    async def song_json(self, path: str) -> dict[str, Any]:
        """GET one of a song's routes; the API's 404 and 409 become tool errors that say what they mean."""
        response = await self.send(path)
        if response.status_code == httpx.codes.NOT_FOUND:
            raise SongNotFoundError
        if response.status_code == httpx.codes.CONFLICT:
            raise SongNotReadyError
        song: dict[str, Any] = checked(response).json()
        return song


def build_server(client: httpx.AsyncClient, scopes: frozenset[str] = frozenset()) -> FastMCP:
    """The server, calling the HTTP API through ``client`` (its base URL and API key already set). ``scopes`` names the
    action tools on offer beside the read-only ones."""
    mcp = FastMCP("karaoke")
    api = KaraokeApi(client)

    add_read_tools(mcp, api)
    add_resources(mcp, api)
    for scope in sorted(scopes):
        ACTIONS[scope](mcp, api)
    return mcp


def add_read_tools(mcp: FastMCP, api: KaraokeApi) -> None:
    """The read-only tools, offered in every scope: search, song details and status, the queue, the phone rooms."""

    @mcp.tool(annotations=READ_ONLY)
    async def search_songs(
        query: Annotated[str | None, Field(max_length=200, description="text in the title or artist")] = None,
        limit: Annotated[int, Field(ge=1, le=200)] = 20,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict[str, object]:
        """Search the song catalog, newest first: how many songs match in all, and one page of them."""
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        if query is not None:
            params["q"] = query
        total, page = await api.songs_page(params)
        return {"total": total, "songs": page}

    @mcp.tool(annotations=READ_ONLY)
    async def song_status(song_id: SongId) -> dict[str, object]:
        """Where a song is in processing (queued, processing, completed or failed), with each stage's state."""
        return await api.song_json(f"/songs/{song_id}/status")

    @mcp.tool(annotations=READ_ONLY)
    async def song_details(song_id: SongId) -> dict[str, object]:
        """A song ready to sing: its title, artist and lyric lines, and what else it has (notes, vocals, a cover)."""
        song = await api.song_json(f"/songs/{song_id}")
        return {
            "song_id": song["song_id"],
            "title": song["title"],
            "artist": song["artist"],
            "lyrics": [line["text"] for line in song["lyrics"]] or song["plain_lyrics"],
            "lyrics_status": song["lyrics_status"],
            "lyrics_aligned": song["lyrics_aligned"],
            "melody_notes": len(song["melody_notes"]),
            "melody_edited": song["melody_edited"],
            "has_vocals": song["vocal_audio_url"] is not None,
            "has_cover": song["cover_url"] is not None,
        }

    @mcp.tool(annotations=READ_ONLY)
    async def get_queue() -> dict[str, object]:
        """The shared singing queue: the turn being sung and the waiting turns, in order, with a version number."""
        return await api.queue()

    @mcp.tool(annotations=READ_ONLY)
    async def list_phone_rooms() -> dict[str, object]:
        """The open phone rooms: each room's code, age and seconds left, and whether the TV's player and a phone are
        connected. Never a room's tokens or its resume secret."""
        return await api.get_object("/api/v1/phone/rooms")

    @mcp.tool(annotations=READ_ONLY)
    async def pipeline_status() -> dict[str, int]:
        """How many songs are queued, being processed, ready (completed) and failed: the processing pipeline at a glance."""
        counts = {}
        for state in ("queued", "processing", "completed", "failed"):
            counts[state], _ = await api.songs_page({"status": state, "limit": 1})
        return counts


def add_resources(mcp: FastMCP, api: KaraokeApi) -> None:
    """The resources an assistant can load as context: the queue, the catalog, and a song's lyrics and notes."""

    @mcp.resource("karaoke://queue", mime_type="application/json")
    async def queue_resource() -> dict[str, object]:
        """The shared singing queue: the turn being sung and the waiting turns, with a version number."""
        return await api.queue()

    @mcp.resource("karaoke://songs", mime_type="application/json")
    async def catalog_resource() -> dict[str, object]:
        """Every song in the catalog, by title: id, title, artist and whether it is ready to sing."""
        songs: list[object] = []
        while True:
            params: dict[str, str | int] = {"sort": "title", "limit": PAGE_SIZE, "offset": len(songs)}
            total, page = await api.songs_page(params)
            songs.extend(page)
            if len(songs) >= total or not page:  # an empty page: the catalog shrank while it was read
                return {"total": total, "songs": songs}

    @mcp.resource("karaoke://songs/{song_id}/lyrics", mime_type="application/json")
    async def lyrics_resource(song_id: str) -> dict[str, object]:
        """A song's lyric lines: timed on the recording's clock when they are timed, else the untimed lines."""
        song = await api.song_json(song_path("/songs/{}", song_id))
        about = {"song_id": song["song_id"], "title": song["title"], "artist": song["artist"]}
        if song["lyrics"]:
            offset = song["lyric_offset"]
            lines = [{**line, "start": line["start"] + offset} for line in song["lyrics"]]
            return {**about, "timed": True, "lines": lines}
        return {**about, "timed": False, "lines": [{"text": text} for text in song["plain_lyrics"]]}

    @mcp.resource("karaoke://songs/{song_id}/notes", mime_type="application/json")
    async def notes_resource(song_id: str) -> dict[str, object]:
        """The melody notes a singer is scored against (MIDI pitch, start and length in seconds), corrected if they were."""
        melody = await api.song_json(song_path("/api/v1/songs/{}/melody", song_id))
        edited = melody["edited"] is not None
        return {"song_id": song_id, "edited": edited, "notes": melody["edited"] if edited else melody["original"]}


def add_queue_actions(mcp: FastMCP, api: KaraokeApi) -> None:
    """The queue scope: what a guest at the party can do on the shared queue."""

    @mcp.tool(annotations=action_hints(destructive=False, idempotent=False))
    async def queue_song(
        song_id: SongId,
        singers: Annotated[list[str], Field(max_length=10, description="who sings; empty: anyone")] = [],  # noqa: B006 - pydantic copies it
        fair: Annotated[bool, Field(description="fair rotation: singers take turns")] = False,  # noqa: FBT002 - a tool argument
    ) -> dict[str, object]:
        """Add a turn to the shared singing queue: this song, sung by these singers (or anyone)."""
        body = {"song_id": song_id, "singers": singers, "fair": fair}
        turn: dict[str, object] = (await api.act("POST", "/api/v1/queue", body)).json()
        return turn

    @mcp.tool(annotations=action_hints(destructive=True, idempotent=False))
    async def next_turn() -> dict[str, object]:
        """Finish the turn being sung and start the next waiting one (on the TV too): who is up now, if anyone."""
        turn: dict[str, object] = (await api.act("POST", "/api/v1/queue/next")).json()
        return turn

    @mcp.tool(annotations=action_hints(destructive=False, idempotent=False))
    async def move_turn(entry_id: TurnId, by: Literal[-1, 1]) -> dict[str, object]:
        """Move a waiting turn one place earlier (-1) or later (1) in the queue."""
        await api.act("POST", f"/api/v1/queue/{entry_id}/move", {"by": by})
        return {"moved": True}

    @mcp.tool(annotations=action_hints(destructive=True, idempotent=True))
    async def remove_turn(entry_id: TurnId) -> dict[str, object]:
        """Take a turn out of the queue, waiting or being sung."""
        await api.act("DELETE", f"/api/v1/queue/{entry_id}")
        return {"removed": True}


MusicPath = Annotated[str, Field(min_length=1, max_length=1000, description="a file's path inside the music folder")]


def add_admin_actions(mcp: FastMCP, api: KaraokeApi) -> None:
    """The admin scope: the music folder. Importing goes through the host-guarded route, so it is in the audit log."""

    @mcp.tool(annotations=READ_ONLY)
    async def list_music_folder(
        query: Annotated[str | None, Field(max_length=200, description="words in the title, artist, album or path")] = None,
    ) -> dict[str, object]:
        """The audio files in the game's music folder (matching ``query``), with what each already has."""
        params: dict[str, str | int] = {} if query is None else {"q": query}
        return await api.get_object("/api/v1/music", params)

    @mcp.tool(annotations=action_hints(destructive=False, idempotent=True, open_world=True))
    async def look_up_song(path: MusicPath) -> dict[str, object]:
        """Look a music-folder file up online (lyrics on LRCLIB, cover art on MusicBrainz) and say what was found."""
        found: dict[str, object] = (await api.act("POST", "/api/v1/music/enrich", {"path": path})).json()
        return found

    @mcp.tool(annotations=action_hints(destructive=False, idempotent=True))
    async def import_songs(paths: Annotated[list[MusicPath], Field(min_length=1, max_length=50)]) -> dict[str, object]:
        """Import music-folder files into the catalog (the files are only read): one result per path."""
        results: dict[str, object] = (await api.act("POST", "/api/v1/music/import", {"paths": paths})).json()
        return results


# The groups of action tools, by scope. The read tools and resources come in every scope.
ACTIONS: dict[str, Callable[[FastMCP, KaraokeApi], None]] = {"queue": add_queue_actions, "admin": add_admin_actions}
SCOPES = frozenset(ACTIONS)
