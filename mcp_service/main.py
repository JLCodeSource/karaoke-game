"""Run the MCP server on stdio, against the game's HTTP API at KARAOKE_API_URL with the key in KARAOKE_API_KEY."""

import asyncio
import os
from collections.abc import Mapping

import httpx

from server import build_server

DEFAULT_API_URL = "http://localhost:8000"  # the game on this machine, as docker-compose.yml publishes it


class ConfigError(Exception):
    """A setting the server needs is missing."""


def client_from_env(env: Mapping[str, str]) -> httpx.AsyncClient:
    """The HTTP client for the game's API, its URL and key from ``env``."""
    key = env.get("KARAOKE_API_KEY")
    if not key:
        message = "KARAOKE_API_KEY is not set: the MCP server calls the game's API with it"
        raise ConfigError(message)
    return httpx.AsyncClient(base_url=env.get("KARAOKE_API_URL", DEFAULT_API_URL), headers={"X-API-Key": key})


def scopes_from_env(env: Mapping[str, str]) -> frozenset[str]:  # noqa: ARG001 - the stub
    return frozenset()


async def serve(env: Mapping[str, str]) -> None:
    """Serve MCP on stdio until the client goes away."""
    async with client_from_env(env) as client:
        await build_server(client).run_async(transport="stdio", show_banner=False)


if __name__ == "__main__":
    asyncio.run(serve(os.environ))
