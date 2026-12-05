"""Starting the server: its settings come from the environment, and it serves MCP on stdio."""

import pytest
import uvicorn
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


Run = tuple[set[str], str | None]  # the tools a run offered, and its transport


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> list[Run]:
    """What each FastMCP.run_async call would have served, recorded instead of serving."""
    recorded: list[Run] = []

    async def run_async(self: FastMCP[object], transport: str | None = None, **_: object) -> None:
        recorded.append(({tool.name for tool in await self.list_tools()}, transport))

    monkeypatch.setattr(FastMCP, "run_async", run_async)
    return recorded


async def test_serve_runs_the_server_on_stdio(runs: list[Run]) -> None:
    await serve(ENV)

    assert runs == [
        ({"get_queue", "list_phone_rooms", "pipeline_status", "search_songs", "song_details", "song_status"}, "stdio")
    ]


def test_the_action_scopes_come_from_karaoke_mcp_scopes() -> None:
    assert scopes_from_env({"KARAOKE_MCP_SCOPES": "queue, admin"}) == {"queue", "admin"}
    assert scopes_from_env({"KARAOKE_MCP_SCOPES": "queue"}) == {"queue"}


def test_without_karaoke_mcp_scopes_the_server_only_reads() -> None:
    assert scopes_from_env({}) == frozenset()
    assert scopes_from_env({"KARAOKE_MCP_SCOPES": " "}) == frozenset()


def test_an_unknown_scope_stops_the_server_rather_than_being_ignored() -> None:
    with pytest.raises(ConfigError, match="KARAOKE_MCP_SCOPES: unknown scope 'everything'"):
        scopes_from_env({"KARAOKE_MCP_SCOPES": "queue,everything"})


async def test_serve_offers_the_actions_of_the_scopes_it_was_given(runs: list[Run]) -> None:
    await serve({**ENV, "KARAOKE_MCP_SCOPES": "queue"})

    [(names, _)] = runs
    assert "queue_song" in names
    assert "import_songs" not in names


@pytest.fixture
def listens(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """The (host, port) each uvicorn server would have listened on, recorded instead of serving."""
    recorded: list[tuple[str, int]] = []

    async def serve_http(self: uvicorn.Server) -> None:
        recorded.append((self.config.host, self.config.port))

    monkeypatch.setattr(uvicorn.Server, "serve", serve_http)
    return recorded


HTTP_ENV = {**ENV, "KARAOKE_MCP_TRANSPORT": "http", "KARAOKE_MCP_TOKEN": "t"}


async def test_with_karaoke_mcp_transport_http_serve_listens_on_every_interface(
    listens: list[tuple[str, int]], runs: list[Run]
) -> None:
    """In its container the server is reached over the compose network, so it listens on 0.0.0.0, port 8000 by default."""
    await serve(HTTP_ENV)

    assert listens == [("0.0.0.0", 8000)]  # noqa: S104 - inside its container
    assert runs == []


async def test_the_http_port_comes_from_karaoke_mcp_port(listens: list[tuple[str, int]]) -> None:
    await serve({**HTTP_ENV, "KARAOKE_MCP_PORT": "9123"})

    assert [port for _, port in listens] == [9123]


async def test_an_unknown_transport_stops_the_server() -> None:
    with pytest.raises(ConfigError, match="KARAOKE_MCP_TRANSPORT: 'sse'"):
        await serve({**ENV, "KARAOKE_MCP_TRANSPORT": "sse"})
