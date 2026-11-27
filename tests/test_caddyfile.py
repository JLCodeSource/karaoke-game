"""ops/Caddyfile: HTTPS must work for a phone opening the game by a LAN IP address (browsers send no SNI for those)."""

import re
import socket
import ssl
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
IP_HOST = "127.0.0.1"


def caddy_image() -> str:
    """The Caddy image docker-compose.yml pins, so the test runs the same server as the stack."""
    match = re.search(r"^\s+image: (caddy:\S+)", (ROOT / "docker-compose.yml").read_text(), re.MULTILINE)
    assert match
    return match.group(1)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind((IP_HOST, 0))
        return int(sock.getsockname()[1])


def docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False)  # noqa: S603, S607


def handshake_without_sni(port: int) -> str:
    """Complete a TLS handshake the way a browser does for an IP literal (no SNI); returns the negotiated version."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # Caddy's own CA is not trusted here; only the handshake is under test
    with (
        socket.create_connection((IP_HOST, port), timeout=5) as raw,
        context.wrap_socket(raw, server_hostname=None) as tls,
    ):
        return tls.version() or ""


def wait_until_serving(container: str, timeout: float = 30) -> None:
    """Block until Caddy logs that it loaded its configuration (it logs to stderr)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and "serving initial configuration" not in docker("logs", container).stderr:
        time.sleep(0.25)


@pytest.fixture
def caddy_on_ip() -> Iterator[int]:
    """Caddy started from ops/Caddyfile with KARAOKE_HOST set to an IP address; yields its HTTPS port."""
    if docker("version").returncode != 0:
        pytest.skip("docker is not available")
    port = free_port()
    name = f"caddyfile-test-{uuid.uuid4().hex[:8]}"
    started = docker(
        *("run", "-d", "--rm", "--name", name, "-p", f"{IP_HOST}:{port}:443"),
        *("-e", f"KARAOKE_HOST={IP_HOST}", "-e", "CADDY_TLS=internal"),
        *("-v", f"{ROOT / 'ops' / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", caddy_image()),
    )
    assert started.returncode == 0, started.stderr
    try:
        wait_until_serving(name)
        yield port
    finally:
        docker("rm", "-f", name)


def test_https_handshake_without_sni_succeeds_on_an_ip_host(caddy_on_ip: int) -> None:
    assert handshake_without_sni(caddy_on_ip).startswith("TLSv1")
