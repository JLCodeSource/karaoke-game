"""The resources: read-only views of the game an assistant can load as context, each one a GET on the HTTP API."""

import json

from fake_api import FakeApi, FastMCPClient
from mcp.types import TextResourceContents

QUEUE = {
    "version": 3,
    "turns": [
        {"entry_id": "e1", "song_id": "s", "title": "Paper Lanterns", "artist": None, "singers": [], "status": "waiting"}
    ],
}


async def read_json(mcp: FastMCPClient, uri: str) -> object:
    [content] = await mcp.read_resource(uri)
    assert isinstance(content, TextResourceContents)
    assert content.mime_type == "application/json"
    return json.loads(content.text)


async def test_the_queue_is_a_resource(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", QUEUE)

    assert await read_json(mcp, "karaoke://queue") == QUEUE
    assert "karaoke://queue" in [str(resource.uri) for resource in await mcp.list_resources()]
