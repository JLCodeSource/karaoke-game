"""The action tools: offered only in the scopes the server was started with, each one a call to the HTTP API route
that does it, so the route's own guards and rate limits decide as they would for any other client."""

import json
from collections.abc import AsyncIterator

import pytest
from fake_api import FakeApi, FastMCPClient, connect, text_of
from test_read_tools import SONG_ID

TURN = {
    "entry_id": "e7",
    "song_id": SONG_ID,
    "title": "Paper Lanterns",
    "artist": None,
    "singers": ["Ada"],
    "status": "waiting",
}


@pytest.fixture
async def queue_mcp(api: FakeApi) -> AsyncIterator[FastMCPClient]:
    """A server started with the queue scope."""
    async with connect(api, frozenset({"queue"})) as client:
        yield client


async def tool_names(mcp: FastMCPClient) -> set[str]:
    return {tool.name for tool in await mcp.list_tools()}


async def test_a_server_without_scopes_offers_no_action_tools(mcp: FastMCPClient) -> None:
    assert "queue_song" not in await tool_names(mcp)


async def test_queue_song_adds_a_turn_through_the_queue_route(api: FakeApi, queue_mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", TURN, status=201)

    result = await queue_mcp.call_tool("queue_song", {"song_id": SONG_ID, "singers": ["Ada"]})

    assert result.structured_content == TURN
    [request] = api.requests
    assert (request.method, json.loads(request.content)) == ("POST", {"song_id": SONG_ID, "singers": ["Ada"], "fair": False})
    [tool] = [tool for tool in await queue_mcp.list_tools() if tool.name == "queue_song"]
    assert tool.annotations is not None
    assert (tool.annotations.read_only_hint, tool.annotations.destructive_hint) == (False, False)


async def test_queueing_a_song_not_ready_to_sing_says_so(api: FakeApi, queue_mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", {"detail": "Song is not ready to sing"}, status=409)

    result = await queue_mcp.call_tool("queue_song", {"song_id": SONG_ID}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "Song is not ready to sing"
