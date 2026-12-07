"""The app sends Caddy's Content-Security-Policy and frame header itself, and the two cannot drift apart."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from security_headers import CONTENT_SECURITY_POLICY, FRAME_OPTIONS

ROOT = Path(__file__).resolve().parent.parent.parent
CADDYFILE = (ROOT / "ops" / "Caddyfile").read_text()
CSP_FILE = ROOT / "frontend" / "e2e" / "csp.txt"


def caddy_header(name: str) -> str:
    """What the Caddyfile's header block sets ``name`` to (a quoted value is unquoted)."""
    match = re.search(rf'^\s*{re.escape(name)}\s+"?([^"\n]+)"?\s*$', CADDYFILE, re.MULTILINE)
    assert match, f"the Caddyfile sets no {name}"
    return match.group(1)


def test_the_policy_is_the_one_caddy_sends() -> None:
    assert caddy_header("Content-Security-Policy") == CONTENT_SECURITY_POLICY
    assert CSP_FILE.read_text().strip() == CONTENT_SECURITY_POLICY


def test_the_policy_allows_only_same_origin_styles() -> None:
    """The pages carry no inline style (frontend/css/), so style-src needs no 'unsafe-inline'."""
    styles = next(part for part in CONTENT_SECURITY_POLICY.split("; ") if part.startswith("style-src"))
    assert styles == "style-src 'self'"


def test_the_frame_header_is_the_one_caddy_sends() -> None:
    assert caddy_header("X-Frame-Options") == FRAME_OPTIONS


@pytest.fixture
def client() -> TestClient:
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.mark.parametrize("path", ["/health", "/api/v1/queue", "/api/v1/no-such-route", "/"])
def test_every_answer_carries_the_policy_over_plain_http(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.headers["content-security-policy"] == caddy_header("Content-Security-Policy")
    assert response.headers["x-frame-options"] == caddy_header("X-Frame-Options")


def test_a_refused_request_carries_them_too(client: TestClient) -> None:
    response = client.post("/api/v1/queue", content=b"x" * (2 * 1024 * 1024))
    assert response.status_code == 413
    assert "content-security-policy" in response.headers
