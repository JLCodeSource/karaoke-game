"""The MCP server: tools an AI assistant can call, each a thin call to the game's HTTP API (never the database)."""

from typing import Annotated

import httpx
from fastmcp import FastMCP
from pydantic import Field

READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}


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

    return mcp
