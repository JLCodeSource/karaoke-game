"""The resources: read-only views of the game an assistant can load as context, each one a GET on the HTTP API."""

import json

import pytest
from fake_api import FakeApi, FastMCPClient
from mcp.shared.exceptions import MCPError
from mcp.types import TextResourceContents
from test_read_tools import SONG, SONG_ID, player_data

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


async def test_the_catalog_resource_stops_at_an_empty_page(api: FakeApi, mcp: FastMCPClient) -> None:
    """Songs deleted while the catalog is read leave it short of the total: it ends there rather than looping."""
    api.answer("/api/v1/songs", [], headers={"X-Total-Count": "5"})

    assert await read_json(mcp, "karaoke://songs") == {"total": 5, "songs": []}
    assert len(api.requests) == 1


async def test_a_songs_timed_lyrics_are_a_resource_on_the_recordings_clock(api: FakeApi, mcp: FastMCPClient) -> None:
    lines = [
        {"text": "Lanterns on the water", "start": 1.0, "duration": 2.0},
        {"text": "Drifting", "start": 3.5, "duration": 0.4},
    ]
    api.answer(f"/songs/{SONG_ID}", player_data(lyrics=lines, lyric_offset=0.5))

    assert await read_json(mcp, f"karaoke://songs/{SONG_ID}/lyrics") == {
        **SONG,
        "timed": True,
        "lines": [
            {"text": "Lanterns on the water", "start": 1.5, "duration": 2.0},
            {"text": "Drifting", "start": 4.0, "duration": 0.4},
        ],
    }


async def test_untimed_lyrics_are_lines_without_times(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/songs/{SONG_ID}", player_data(lyrics=[], plain_lyrics=["Paper boats", "On the tide"]))

    assert await read_json(mcp, f"karaoke://songs/{SONG_ID}/lyrics") == {
        **SONG,
        "timed": False,
        "lines": [{"text": "Paper boats"}, {"text": "On the tide"}],
    }


async def test_the_lyrics_of_an_unknown_song_say_so(mcp: FastMCPClient) -> None:
    with pytest.raises(MCPError, match="^Song not found$"):
        await mcp.read_resource(f"karaoke://songs/{SONG_ID}/lyrics")


async def test_the_lyrics_of_a_song_in_processing_point_to_its_status(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/songs/{SONG_ID}", {"detail": "Song data not ready"}, status=409)

    with pytest.raises(MCPError, match="still being processed"):
        await mcp.read_resource(f"karaoke://songs/{SONG_ID}/lyrics")


async def test_a_malformed_song_id_in_a_resource_never_reaches_the_api(api: FakeApi, mcp: FastMCPClient) -> None:
    with pytest.raises(MCPError, match="^Not a song id$"):
        await mcp.read_resource("karaoke://songs/not-a-song/lyrics")
    assert api.requests == []


ORIGINAL = [{"pitch": 60, "start": 1.0, "duration": 0.5}, {"pitch": 62, "start": 1.5, "duration": 0.5}]
EDITED = [{"pitch": 60, "start": 1.0, "duration": 0.5}, {"pitch": 64, "start": 1.5, "duration": 0.5}]


async def test_a_songs_melody_notes_are_a_resource(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/api/v1/songs/{SONG_ID}/melody", {"original": ORIGINAL, "edited": None})

    assert await read_json(mcp, f"karaoke://songs/{SONG_ID}/notes") == {"song_id": SONG_ID, "edited": False, "notes": ORIGINAL}


async def test_corrected_notes_are_the_ones_given_as_they_are_the_ones_scored(api: FakeApi, mcp: FastMCPClient) -> None:
    api.answer(f"/api/v1/songs/{SONG_ID}/melody", {"original": ORIGINAL, "edited": EDITED})

    assert await read_json(mcp, f"karaoke://songs/{SONG_ID}/notes") == {"song_id": SONG_ID, "edited": True, "notes": EDITED}


async def test_the_notes_of_an_unknown_song_or_a_bad_id_say_so(api: FakeApi, mcp: FastMCPClient) -> None:
    with pytest.raises(MCPError, match="^Song not found$"):
        await mcp.read_resource(f"karaoke://songs/{SONG_ID}/notes")
    with pytest.raises(MCPError, match="^Not a song id$"):
        await mcp.read_resource("karaoke://songs/not-a-song/notes")
    assert len(api.requests) == 1  # only the first one asked the API
