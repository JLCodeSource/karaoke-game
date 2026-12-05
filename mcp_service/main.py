"""Run the MCP server, against the game's HTTP API at KARAOKE_API_URL with the key in KARAOKE_API_KEY, offering the
actions of the scopes in KARAOKE_MCP_SCOPES: on stdio, or on streamable HTTP (KARAOKE_MCP_TRANSPORT=http) for clients
that send KARAOKE_MCP_TOKEN."""

import asyncio
import hmac
import os
from collections.abc import Mapping

import httpx
import uvicorn
from fastmcp.server.auth import AccessToken, TokenVerifier
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from server import SCOPES, build_server

DEFAULT_API_URL = "http://localhost:8000"  # the game on this machine, as docker-compose.yml publishes it
DEFAULT_HTTP_PORT = 8000  # inside the container; Caddy is the only way in (docker-compose.yml)


class ConfigError(Exception):
    """A setting the server needs is missing, or is not one it knows."""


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


class BearerToken(TokenVerifier):
    """Lets in a client that sends the one token the server was given (``Authorization: Bearer <token>``)."""

    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token

    async def verify_token(self, token: str) -> AccessToken | None:
        if not hmac.compare_digest(token.encode(), self._token.encode()):
            return None
        return AccessToken(token=token, client_id="karaoke-mcp-client", scopes=[])


async def health(_: Request) -> Response:
    """The compose health check: the server is up (it says nothing about the game's API)."""
    return JSONResponse({"status": "ok"})


def http_app(env: Mapping[str, str]) -> Starlette:
    """The server as an ASGI app on streamable HTTP at /mcp. Anyone who reaches it could use the API key's actions, so a
    client must send the token in KARAOKE_MCP_TOKEN; /health needs none."""
    token = env.get("KARAOKE_MCP_TOKEN")
    if not token:
        message = "KARAOKE_MCP_TOKEN is not set: on HTTP the MCP server lets in only clients that send it"
        raise ConfigError(message)
    mcp = build_server(client_from_env(env), scopes_from_env(env))
    mcp.auth = BearerToken(token)
    mcp.custom_route("/health", methods=["GET"])(health)
    # Stateless JSON: every request stands alone, so a proxy in front needs no session affinity or streaming
    return mcp.http_app(path="/mcp", stateless_http=True, json_response=True)


async def serve(env: Mapping[str, str]) -> None:
    """Serve MCP on the transport in KARAOKE_MCP_TRANSPORT: stdio (the default) until the client goes away, or http,
    listening on every interface (its container is reached over the compose network) at KARAOKE_MCP_PORT."""
    transport = env.get("KARAOKE_MCP_TRANSPORT", "stdio")
    if transport == "http":
        port = int(env.get("KARAOKE_MCP_PORT", DEFAULT_HTTP_PORT))
        await uvicorn.Server(uvicorn.Config(http_app(env), host="0.0.0.0", port=port)).serve()  # noqa: S104 - in its container
        return
    if transport != "stdio":
        message = f"KARAOKE_MCP_TRANSPORT: {transport!r} is not a transport (stdio or http)"
        raise ConfigError(message)
    async with client_from_env(env) as client:
        await build_server(client, scopes_from_env(env)).run_async(transport="stdio", show_banner=False)


if __name__ == "__main__":
    asyncio.run(serve(os.environ))
