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


ENTRY_ID = "7c1e5a90-3d2b-4f8e-9a61-0b2c4d6e8f10"


def hints(tool: object) -> tuple[object, object]:
    annotations = getattr(tool, "annotations", None)
    return getattr(annotations, "destructive_hint", None), getattr(annotations, "idempotent_hint", None)


async def test_next_turn_ends_the_current_turn_and_says_who_is_up(api: FakeApi, queue_mcp: FastMCPClient) -> None:
    api.answer("/api/v1/queue/next", {"turn": {**TURN, "status": "singing"}})

    result = await queue_mcp.call_tool("next_turn", {})

    assert result.structured_content == {"turn": {**TURN, "status": "singing"}}
    assert api.requests[0].method == "POST"


async def test_move_turn_moves_a_waiting_turn_one_place(api: FakeApi, queue_mcp: FastMCPClient) -> None:
    api.answer(f"/api/v1/queue/{ENTRY_ID}/move", None, status=204)

    result = await queue_mcp.call_tool("move_turn", {"entry_id": ENTRY_ID, "by": -1})

    assert result.structured_content == {"moved": True}
    [request] = api.requests
    assert (request.method, json.loads(request.content)) == ("POST", {"by": -1})


async def test_remove_turn_takes_a_turn_out_and_an_unknown_one_says_so(api: FakeApi, queue_mcp: FastMCPClient) -> None:
    api.answer(f"/api/v1/queue/{ENTRY_ID}", None, status=204)

    assert (await queue_mcp.call_tool("remove_turn", {"entry_id": ENTRY_ID})).structured_content == {"removed": True}
    assert api.requests[0].method == "DELETE"
    api.answer(f"/api/v1/queue/{ENTRY_ID}", {"detail": "No such turn"}, status=404)
    result = await queue_mcp.call_tool("remove_turn", {"entry_id": ENTRY_ID}, raise_on_error=False)
    assert (result.is_error, text_of(result)) == (True, "No such turn")


async def test_a_malformed_turn_id_never_reaches_the_api(api: FakeApi, queue_mcp: FastMCPClient) -> None:
    result = await queue_mcp.call_tool("remove_turn", {"entry_id": "../songs/x"}, raise_on_error=False)

    assert result.is_error
    assert "entry_id" in text_of(result)
    assert api.requests == []


async def test_the_queue_actions_say_which_ones_destroy_and_which_repeat_safely(queue_mcp: FastMCPClient) -> None:
    tools = {tool.name: tool for tool in await queue_mcp.list_tools()}

    assert hints(tools["next_turn"]) == (True, False)  # ends the turn being sung
    assert hints(tools["move_turn"]) == (False, False)
    assert hints(tools["remove_turn"]) == (True, True)  # removing it twice leaves the queue as once


@pytest.fixture
async def admin_mcp(api: FakeApi) -> AsyncIterator[FastMCPClient]:
    """A server started with the admin scope (the music folder)."""
    async with connect(api, frozenset({"admin"})) as client:
        yield client


async def test_the_music_folder_tools_come_only_with_the_admin_scope(mcp: FastMCPClient, queue_mcp: FastMCPClient) -> None:
    folder_tools = {"list_music_folder", "look_up_song", "import_songs"}
    assert not folder_tools & await tool_names(mcp)
    assert not folder_tools & await tool_names(queue_mcp)


async def test_list_music_folder_searches_the_folder(api: FakeApi, admin_mcp: FastMCPClient) -> None:
    listing = {"configured": True, "total": 1, "files": [{"path": "night/tune.mp3", "title": "Tune", "artist": "Band"}]}
    api.answer("/api/v1/music", listing)

    assert (await admin_mcp.call_tool("list_music_folder", {"query": "tune"})).structured_content == listing
    assert dict(api.requests[0].url.params) == {"q": "tune"}


async def test_look_up_song_asks_the_online_sources_through_the_enrich_route(api: FakeApi, admin_mcp: FastMCPClient) -> None:
    found = {"path": "night/tune.mp3", "looked_for": ["Band - Tune"], "lyrics": None, "art": None}
    api.answer("/api/v1/music/enrich", found)

    assert (await admin_mcp.call_tool("look_up_song", {"path": "night/tune.mp3"})).structured_content == found
    assert json.loads(api.requests[0].content) == {"path": "night/tune.mp3"}
    [tool] = [tool for tool in await admin_mcp.list_tools() if tool.name == "look_up_song"]
    assert tool.annotations is not None
    assert tool.annotations.open_world_hint is True  # it asks LRCLIB and MusicBrainz


async def test_import_songs_imports_chosen_files_through_the_host_guarded_route(
    api: FakeApi, admin_mcp: FastMCPClient
) -> None:
    results = {"results": [{"path": "night/tune.mp3", "status": "imported", "song_id": SONG_ID, "reason": None}]}
    api.answer("/api/v1/music/import", results)

    assert (await admin_mcp.call_tool("import_songs", {"paths": ["night/tune.mp3"]})).structured_content == results
    [request] = api.requests
    assert (request.method, json.loads(request.content)) == ("POST", {"paths": ["night/tune.mp3"]})


async def test_an_import_the_route_refuses_to_the_key_says_so(api: FakeApi, admin_mcp: FastMCPClient) -> None:
    api.answer("/api/v1/music/import", {"detail": "Sign in as a host, or send the API key"}, status=401)

    result = await admin_mcp.call_tool("import_songs", {"paths": ["night/tune.mp3"]}, raise_on_error=False)

    assert (result.is_error, text_of(result)) == (True, "The karaoke API refused the API key: check KARAOKE_API_KEY")
