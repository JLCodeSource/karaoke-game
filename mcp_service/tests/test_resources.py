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


def songs(count: int) -> list[dict[str, object]]:
    return [
        {"song_id": f"id-{i}", "title": f"Invented Tune {i:03d}", "artist": "The Invented Band", "status": "completed"}
        for i in range(count)
    ]


async def test_the_catalog_is_a_resource_of_every_song_in_title_order(api: FakeApi, mcp: FastMCPClient) -> None:
    api.catalog(songs(3))

    assert await read_json(mcp, "karaoke://songs") == {"total": 3, "songs": songs(3)}
    [request] = api.requests
    assert request.url.params["sort"] == "title"


async def test_the_catalog_resource_pages_through_a_large_catalog(api: FakeApi, mcp: FastMCPClient) -> None:
    api.catalog(songs(450))  # the API answers at most 200 songs a page

    catalog = await read_json(mcp, "karaoke://songs")

    assert catalog == {"total": 450, "songs": songs(450)}
    assert [request.url.params["offset"] for request in api.requests] == ["0", "200", "400"]
