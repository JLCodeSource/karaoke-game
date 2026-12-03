"""The MCP server: tools an AI assistant can call, each a thin call to the game's HTTP API (never the database)."""

import httpx
from fastmcp import FastMCP


def build_server(api: httpx.AsyncClient) -> FastMCP:  # noqa: ARG001 - the stub, until a tool calls the API
    """The server, calling the HTTP API through ``api`` (its base URL and API key already set)."""
    return FastMCP("karaoke")
