"""The read-only tools: each one a GET on the game's HTTP API, with the API key, its answer passed back as is."""

from fake_api import API_KEY, FakeApi, FastMCPClient, text_of

SONG_ID = "0b8f8a52-6b0e-4d55-9a37-1f9a1d2c3e4f"
SONG = {"song_id": SONG_ID, "title": "Paper Lanterns", "artist": "The Invented Band"}
STATUS = {"song_id": SONG_ID, "status": "processing", "progress": 50, "stages": {}, "error": None}


async def test_search_songs_asks_the_catalog_with_the_api_key(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/songs", [SONG], headers={"X-Total-Count": "41"})

    result = await mcp.call_tool("search_songs", {"query": "lantern", "limit": 5, "offset": 10})

    assert result.structured_content == {"total": 41, "songs": [SONG]}
    [request] = api.requests
    assert request.headers["X-API-Key"] == API_KEY
    assert dict(request.url.params) == {"q": "lantern", "limit": "5", "offset": "10"}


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


def player_data(**changes: object) -> dict[str, object]:
    """What GET /songs/{id} answers for a song ready to sing: everything the player needs."""
    data: dict[str, object] = {
        **SONG,
        "lyrics": [{"text": "Lanterns on the water", "start": 1.0, "duration": 2.0}, {"text": "Drifting", "start": 3.5}],
        "plain_lyrics": [],
        "melody_notes": [{"start": 1.0, "end": 1.4, "pitch": 60}, {"start": 1.5, "end": 2.0, "pitch": 62}],
        "audio_url": f"/data/accompaniment/{SONG_ID}",
        "vocal_audio_url": None,
        "lyric_offset": 0.0,
        "melody_edited": False,
        "lyrics_aligned": True,
        "lyric_words": None,
        "lyrics_status": "found",
        "lyrics_reason": None,
        "cover_url": None,
    }
    return data | changes


async def test_song_details_sum_up_the_song_without_its_note_by_note_data(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/songs/{SONG_ID}", player_data())

    result = await mcp.call_tool("song_details", {"song_id": SONG_ID})

    assert result.structured_content == {
        **SONG,
        "lyrics": ["Lanterns on the water", "Drifting"],
        "lyrics_status": "found",
        "lyrics_aligned": True,
        "melody_notes": 2,
        "melody_edited": False,
        "has_vocals": False,
        "has_cover": False,
    }


async def test_song_details_give_untimed_lyrics_when_there_are_no_timed_ones(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/songs/{SONG_ID}", player_data(lyrics=[], plain_lyrics=["Paper boats"], lyrics_aligned=False))

    result = await mcp.call_tool("song_details", {"song_id": SONG_ID})

    assert isinstance(result.structured_content, dict)
    assert result.structured_content["lyrics"] == ["Paper boats"]


async def test_song_details_of_a_song_still_in_processing_point_to_its_status(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/songs/{SONG_ID}", {"detail": "Song data not ready"}, status=409)

    result = await mcp.call_tool("song_details", {"song_id": SONG_ID}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "The song is still being processed: song_status says how far it has got"


QUEUE = {
    "version": 7,
    "turns": [
        {
            "entry_id": "e1",
            "song_id": SONG_ID,
            "title": "Paper Lanterns",
            "artist": None,
            "singers": ["Ada"],
            "status": "singing",
        }
    ],
}


async def test_get_queue_is_the_shared_singing_queue(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", QUEUE)

    result = await mcp.call_tool("get_queue", {})

    assert result.structured_content == QUEUE


async def test_get_queue_without_the_catalog_database_says_so(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", {"detail": "The shared queue needs the catalog database"}, status=503)

    result = await mcp.call_tool("get_queue", {}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "The shared queue needs the catalog database"


async def test_a_refused_api_key_is_a_tool_error_naming_the_setting(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", {"detail": "Missing or invalid API key"}, status=401)

    result = await mcp.call_tool("get_queue", {}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "The karaoke API refused the API key: check KARAOKE_API_KEY"


async def test_an_api_failure_is_a_tool_error_with_its_status_only(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue", {"detail": "Internal Server Error"}, status=500)

    result = await mcp.call_tool("get_queue", {}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "The karaoke API failed (HTTP 500)"


async def test_an_api_that_is_not_running_is_a_tool_error_saying_so(api: FakeApi, mcp: FastMCPClient) -> None:
    api.down = True

    result = await mcp.call_tool("search_songs", {}, raise_on_error=False)

    assert result.is_error
    assert text_of(result) == "Can't reach the karaoke API: check KARAOKE_API_URL and that the game is running"


async def test_pipeline_status_counts_the_songs_in_each_processing_state(api: FakeApi, mcp: FastMCPClient) -> None:
    states = ["completed", "completed", "processing", "failed", "queued", "queued", "queued"]
    api.catalog([{"song_id": f"id-{i}", "title": "Tune", "status": state} for i, state in enumerate(states)])

    result = await mcp.call_tool("pipeline_status", {})

    assert result.structured_content == {"queued": 3, "processing": 1, "completed": 2, "failed": 1}
    assert all(request.url.params["limit"] == "1" for request in api.requests)  # only the counts are wanted


ROOMS = {
    "rooms": [
        {
            "room": "aB3dE5fG",
            "age_seconds": 90,
            "expires_in_seconds": 14310,
            "player_connected": True,
            "phone_connected": False,
        }
    ]
}


async def test_list_phone_rooms_is_the_apis_room_listing_with_the_key(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer("/api/v1/phone/rooms", ROOMS)

    result = await mcp.call_tool("list_phone_rooms", {})

    assert result.structured_content == ROOMS
    [request] = api.requests
    assert request.method == "GET"
    assert request.headers["X-API-Key"] == API_KEY


async def test_list_phone_rooms_is_read_only(mcp: FastMCPClient) -> None:
    [tool] = [tool for tool in await mcp.list_tools() if tool.name == "list_phone_rooms"]

    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
