"""The read-only tools: each one a GET on the game's HTTP API, with the API key, its answer passed back as is."""

from fake_api import API_KEY, FakeApi, FastMCPClient, text_of

SONG = {"song_id": "0b8f8a52-6b0e-4d55-9a37-1f9a1d2c3e4f", "title": "Paper Lanterns", "artist": "The Invented Band"}


async def test_search_songs_asks_the_catalog_with_the_api_key(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/songs", [SONG], headers={"X-Total-Count": "41"})

    result = await mcp.call_tool("search_songs", {"query": "lantern", "limit": 5, "offset": 10})

    assert result.structured_content == {"total": 41, "songs": [SONG]}
    [request] = api.requests
    assert request.headers["X-API-Key"] == API_KEY
    assert dict(request.url.params) == {"q": "lantern", "limit": "5", "offset": "10"}


SONG_ID = str(SONG["song_id"])
STATUS = {"song_id": SONG_ID, "status": "processing", "progress": 50, "stages": {}, "error": None}


async def test_song_status_is_the_apis_processing_status(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/songs/{SONG_ID}/status", STATUS)

    result = await mcp.call_tool("song_status", {"song_id": SONG_ID})

    assert result.structured_content == STATUS


async def test_an_unknown_song_is_a_tool_error_saying_so(mcp: FastMCPClient) -> None:
    result = await mcp.call_tool("song_status", {"song_id": SONG_ID}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "Song not found"


async def test_a_malformed_song_id_never_reaches_the_api(api: FakeApi, mcp: FastMCPClient) -> None:
    result = await mcp.call_tool("song_status", {"song_id": "../api/v1/music"}, raise_on_error=False)

    assert result.is_error
    assert "song_id" in text_of(result)  # refused as an argument, by the tool's input schema
    assert api.requests == []
