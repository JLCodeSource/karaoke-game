"""The MCP server's compose service (the mcp profile) through Caddy (the https profile), as an assistant reaches it.

Needs the e2e stack with both profiles on (scripts/test-changed.sh starts it so). Caddy's certificate comes from its own
local authority, which this machine does not trust, so the client skips verification: TLS is not under test here.
"""

import os
import time

import httpx
import pytest

pytestmark = pytest.mark.e2e

MCP_URL = os.getenv("E2E_MCP_URL", "https://localhost:8443/mcp")
TOKEN = os.getenv("KARAOKE_MCP_TOKEN", "e2e-mcp-token")
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
STARTUP = 120  # seconds the MCP server and Caddy may take to answer after `up`
HTTP_OK = 200
HTTP_UNAUTHORIZED = 401


def rpc(method: str, params: dict[str, object] | None = None, token: str | None = TOKEN) -> httpx.Response:
    """One JSON-RPC request to the MCP endpoint, retried while Caddy has nothing behind it yet (502)."""
    headers = HEADERS | ({"Authorization": f"Bearer {token}"} if token else {})
    body: dict[str, object] = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    deadline = time.monotonic() + STARTUP
    while True:
        try:
            response = httpx.post(MCP_URL, json=body, headers=headers, verify=False, timeout=30)  # noqa: S501 - see module docstring
        except httpx.TransportError:
            response = None
        if response is not None and response.status_code not in {502, 503}:
            return response
        assert time.monotonic() < deadline, f"no MCP server behind {MCP_URL}"
        time.sleep(1)


def test_without_the_token_caddy_passes_on_the_mcp_servers_refusal() -> None:
    response = rpc("tools/list", token=None)
    assert response.status_code == HTTP_UNAUTHORIZED
    assert "content-security-policy" in response.headers


def test_an_assistant_with_the_token_lists_the_tools_over_https() -> None:
    response = rpc("tools/list")
    assert response.status_code == HTTP_OK, response.text
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert {"search_songs", "song_details", "get_queue"} <= names
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_tool_call_reaches_the_game_through_the_mcp_server() -> None:
    """search_songs is a call to the game's API with the stack's key: a page of the catalog comes back, not an error."""
    response = rpc("tools/call", {"name": "search_songs", "arguments": {"limit": 1}})
    assert response.status_code == HTTP_OK, response.text
    result = response.json()["result"]
    assert result["isError"] is False, result
    assert "total" in result["structuredContent"]
