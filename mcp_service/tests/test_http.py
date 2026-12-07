"""The server on streamable HTTP (KARAOKE_MCP_TRANSPORT=http): only a client with the MCP token gets in."""

from collections.abc import Iterator

import pytest
from starlette.testclient import TestClient

from main import ConfigError, http_app

TOKEN = "mcp-token-for-the-tests"  # noqa: S105 - a test value
ENV = {"KARAOKE_API_URL": "http://192.0.2.10:8000", "KARAOKE_API_KEY": "k", "KARAOKE_MCP_TOKEN": TOKEN}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


@pytest.fixture
def http() -> Iterator[TestClient]:
    with TestClient(http_app(ENV)) as client:
        yield client


def test_a_request_without_the_token_is_refused(http: TestClient) -> None:
    response = http.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS)
    assert response.status_code == 401


def test_a_request_with_a_wrong_token_is_refused(http: TestClient) -> None:
    response = http.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS | {"Authorization": "Bearer not-the-token"})
    assert response.status_code == 401


def test_a_client_with_the_token_lists_the_tools(http: TestClient) -> None:
    response = http.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS | {"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200, response.text
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert names == {"get_queue", "list_phone_rooms", "pipeline_status", "search_songs", "song_details", "song_status"}


def test_the_health_check_needs_no_token(http: TestClient) -> None:
    response = http.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_without_a_token_the_http_server_will_not_start() -> None:
    """On HTTP anyone who reaches the port could use the API key's actions, so a token is not optional there."""
    with pytest.raises(ConfigError, match="KARAOKE_MCP_TOKEN is not set"):
        http_app({key: value for key, value in ENV.items() if key != "KARAOKE_MCP_TOKEN"})
