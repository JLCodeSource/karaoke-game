"""The read-only tools: each one a GET on the game's HTTP API, with the API key, its answer passed back as is."""

from fake_api import API_KEY, FakeApi, FastMCPClient

SONG = {"song_id": "0b8f8a52-6b0e-4d55-9a37-1f9a1d2c3e4f", "title": "Paper Lanterns", "artist": "The Invented Band"}


async def test_search_songs_asks_the_catalog_with_the_api_key(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/songs", [SONG], headers={"X-Total-Count": "41"})

    result = await mcp.call_tool("search_songs", {"query": "lantern", "limit": 5, "offset": 10})

    assert result.structured_content == {"total": 41, "songs": [SONG]}
    [request] = api.requests
    assert request.headers["X-API-Key"] == API_KEY
    assert dict(request.url.params) == {"q": "lantern", "limit": "5", "offset": "10"}
