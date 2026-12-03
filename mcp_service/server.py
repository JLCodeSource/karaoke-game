"""The MCP server: tools an AI assistant can call, each a thin call to the game's HTTP API (never the database)."""

from typing import Annotated

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
SongId = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", description="the song's id")
]


class SongNotFoundError(ToolError):
    def __init__(self) -> None:
        super().__init__("Song not found")


class SongNotReadyError(ToolError):
    def __init__(self) -> None:
        super().__init__("The song is still being processed: song_status says how far it has got")


def build_server(api: httpx.AsyncClient) -> FastMCP:
    """The server, calling the HTTP API through ``api`` (its base URL and API key already set)."""
    mcp = FastMCP("karaoke")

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
        response = await api.get("/api/v1/songs", params=params)
        response.raise_for_status()
        return {"total": int(response.headers["X-Total-Count"]), "songs": response.json()}

    @mcp.tool(annotations=READ_ONLY)
    async def song_status(song_id: SongId) -> dict[str, object]:
        """Where a song is in processing (queued, processing, completed or failed), with each stage's state."""
        response = await api.get(f"/songs/{song_id}/status")
        if response.status_code == httpx.codes.NOT_FOUND:
            raise SongNotFoundError
        response.raise_for_status()
        result: dict[str, object] = response.json()
        return result

    @mcp.tool(annotations=READ_ONLY)
    async def song_details(song_id: SongId) -> dict[str, object]:
        """A song ready to sing: its title, artist and lyric lines, and what else it has (notes, vocals, a cover)."""
        response = await api.get(f"/songs/{song_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            raise SongNotFoundError
        if response.status_code == httpx.codes.CONFLICT:
            raise SongNotReadyError
        response.raise_for_status()
        song = response.json()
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

    return mcp
