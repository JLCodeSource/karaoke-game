"""Starting the server: its settings come from the environment, and it serves MCP on stdio."""

import pytest
from fastmcp import FastMCP

from main import ConfigError, client_from_env, scopes_from_env, serve

ENV = {"KARAOKE_API_URL": "http://192.0.2.10:8000", "KARAOKE_API_KEY": "key-from-the-environment"}


async def test_the_api_client_uses_the_url_and_key_from_the_environment() -> None:
    async with client_from_env(ENV) as client:
        assert client.base_url == "http://192.0.2.10:8000"
        assert client.headers["X-API-Key"] == "key-from-the-environment"


async def test_the_api_url_defaults_to_the_game_on_this_machine() -> None:
    async with client_from_env({"KARAOKE_API_KEY": "k"}) as client:
        assert client.base_url == "http://localhost:8000"


def test_without_an_api_key_the_server_will_not_start() -> None:
    with pytest.raises(ConfigError, match="KARAOKE_API_KEY is not set"):
        client_from_env({"KARAOKE_API_URL": "http://192.0.2.10:8000"})


async def test_serve_runs_the_server_on_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[tuple[str, str | None]] = []

    async def run_async(self: FastMCP[object], transport: str | None = None, **_: object) -> None:
        tools = await self.list_tools()
        runs.append((",".join(sorted(tool.name for tool in tools)), transport))

    monkeypatch.setattr(FastMCP, "run_async", run_async)

    await serve(ENV)

    assert runs == [("get_queue,pipeline_status,search_songs,song_details,song_status", "stdio")]


def test_the_action_scopes_come_from_karaoke_mcp_scopes() -> None:
    assert scopes_from_env({"KARAOKE_MCP_SCOPES": "queue, admin"}) == {"queue", "admin"}
    assert scopes_from_env({"KARAOKE_MCP_SCOPES": "queue"}) == {"queue"}


def test_without_karaoke_mcp_scopes_the_server_only_reads() -> None:
    assert scopes_from_env({}) == frozenset()
    assert scopes_from_env({"KARAOKE_MCP_SCOPES": " "}) == frozenset()


def test_an_unknown_scope_stops_the_server_rather_than_being_ignored() -> None:
    with pytest.raises(ConfigError, match="KARAOKE_MCP_SCOPES: unknown scope 'everything'"):
        scopes_from_env({"KARAOKE_MCP_SCOPES": "queue,everything"})


async def test_serve_offers_the_actions_of_the_scopes_it_was_given(monkeypatch: pytest.MonkeyPatch) -> None:
    names: list[set[str]] = []

    async def run_async(self: FastMCP[object], transport: str | None = None, **_: object) -> None:  # noqa: ARG001 - FastMCP's signature
        names.append({tool.name for tool in await self.list_tools()})

    monkeypatch.setattr(FastMCP, "run_async", run_async)

    await serve({**ENV, "KARAOKE_MCP_SCOPES": "queue"})

    assert "queue_song" in names[0]
    assert "import_songs" not in names[0]
