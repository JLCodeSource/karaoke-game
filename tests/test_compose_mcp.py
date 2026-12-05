"""The MCP server's compose service: off unless asked for (the mcp profile), on streamable HTTP, reached only through
Caddy (mcp_service/README.md)."""

import re

from tests.compose_support import ROOT, base_resolved, stack_environment
from tests.test_compose_security import compose_services

SERVICE = "mcp-service"
TOKEN = "token-for-the-tests"  # noqa: S105 - a test value


def mcp_service() -> dict[str, object]:
    return compose_services()[SERVICE]


def test_the_mcp_server_is_off_unless_its_profile_is_on() -> None:
    assert SERVICE not in base_resolved(stack_environment())["services"]
    assert mcp_service()["profiles"] == ["mcp"]


def test_the_mcp_server_publishes_no_port_so_caddy_is_the_only_way_in() -> None:
    assert not mcp_service().get("ports")


def test_the_mcp_server_serves_http_against_the_app_inside_the_compose_network() -> None:
    environment = mcp_service()["environment"]
    assert isinstance(environment, dict)
    assert environment["KARAOKE_MCP_TRANSPORT"] == "http"
    assert environment["KARAOKE_API_URL"] == "http://karaoke-app:5000"


def test_the_token_scopes_and_api_key_come_from_env() -> None:
    services = base_resolved(stack_environment(COMPOSE_PROFILES="mcp", KARAOKE_MCP_TOKEN=TOKEN, KARAOKE_MCP_SCOPES="queue"))[
        "services"
    ]
    environment = services[SERVICE]["environment"]  # type: ignore[index]
    assert environment["KARAOKE_MCP_TOKEN"] == TOKEN
    assert environment["KARAOKE_MCP_SCOPES"] == "queue"
    assert environment["KARAOKE_API_KEY"] == stack_environment()["KARAOKE_API_KEY"]


def test_with_no_scopes_set_the_server_only_reads() -> None:
    environment = mcp_service()["environment"]
    assert isinstance(environment, dict)
    assert environment["KARAOKE_MCP_SCOPES"] == ""


def test_compose_checks_the_mcp_servers_health_endpoint() -> None:
    healthcheck = mcp_service()["healthcheck"]
    assert isinstance(healthcheck, dict)
    assert "http://127.0.0.1:8000/health" in " ".join(healthcheck["test"])


def test_env_example_documents_the_mcp_settings() -> None:
    text = (ROOT / ".env.example").read_text()
    assert re.search(r"^KARAOKE_MCP_TOKEN=$", text, re.MULTILINE)
    assert re.search(r"^KARAOKE_MCP_SCOPES=", text, re.MULTILINE)
