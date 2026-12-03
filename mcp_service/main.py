"""Run the MCP server on stdio, against the game's HTTP API at KARAOKE_API_URL with the key in KARAOKE_API_KEY, offering
the actions of the scopes in KARAOKE_MCP_SCOPES."""

import asyncio
import os
from collections.abc import Mapping

import httpx
from starlette.applications import Starlette

from server import SCOPES, build_server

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


def scopes_from_env(env: Mapping[str, str]) -> frozenset[str]:
    """The action scopes in KARAOKE_MCP_SCOPES (comma separated); none, so read-only, when it is unset or blank."""
    scopes = frozenset(name.strip() for name in env.get("KARAOKE_MCP_SCOPES", "").split(",") if name.strip())
    if unknown := sorted(scopes - SCOPES):
        message = f"KARAOKE_MCP_SCOPES: unknown scope {unknown[0]!r} (known: {', '.join(sorted(SCOPES))})"
        raise ConfigError(message)
    return scopes


def http_app(env: Mapping[str, str]) -> Starlette:  # noqa: ARG001 - stub until the feat: commit
    """The server as an ASGI app on streamable HTTP."""
    return Starlette()


async def serve(env: Mapping[str, str]) -> None:
    """Serve MCP on stdio until the client goes away."""
    async with client_from_env(env) as client:
        await build_server(client, scopes_from_env(env)).run_async(transport="stdio", show_banner=False)


if __name__ == "__main__":
    asyncio.run(serve(os.environ))
