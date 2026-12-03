"""Run the MCP server on stdio, against the game's HTTP API at KARAOKE_API_URL with the key in KARAOKE_API_KEY."""

from collections.abc import Mapping

import httpx


class ConfigError(Exception):
    """A setting the server needs is missing."""


def client_from_env(env: Mapping[str, str]) -> httpx.AsyncClient:  # noqa: ARG001 - the stub
    return httpx.AsyncClient()


async def serve(env: Mapping[str, str]) -> None:
    """Serve MCP on stdio until the client goes away."""
