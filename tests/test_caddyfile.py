"""ops/Caddyfile: HTTPS must work for a phone opening the game by a LAN IP address (browsers send no SNI for those)."""

import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
IP_HOST = "127.0.0.1"
RETRY_INTERVAL = 0.25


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


def handshake_without_sni(port: int, timeout: float = 0) -> str:
    """Complete a TLS handshake the way a browser does for an IP literal (no SNI); returns the negotiated version.

    Caddy accepts connections before it has issued its internal certificate for the IP and answers those with an
    internal_error alert, so a failed handshake is retried until `timeout` seconds have passed, then re-raised.
    """
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # Caddy's own CA is not trusted here; only the handshake is under test
    deadline = time.monotonic() + timeout
    while True:
        try:
            with (
                socket.create_connection((IP_HOST, port), timeout=5) as raw,
                context.wrap_socket(raw, server_hostname=None) as tls,
            ):
                return tls.version() or ""
        except ssl.SSLError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(RETRY_INTERVAL)


def wait_until_serving(container: str, timeout: float = 30) -> None:
    """Block until Caddy logs that it loaded its configuration (it logs to stderr)."""
    deadline = time.monotonic() + timeout
    while "serving initial configuration" not in docker("logs", container).stderr:
        assert time.monotonic() < deadline, f"{container} never logged its configuration"
        time.sleep(RETRY_INTERVAL)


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
    assert handshake_without_sni(caddy_on_ip, timeout=30).startswith("TLSv1")


TLS_INTERNAL_ERROR_ALERT = bytes([21, 3, 3, 0, 2, 2, 80])  # fatal alert 80, what Caddy sends before it has a cert


@pytest.fixture
def flaky_tls_server(tmp_path: Path) -> Iterator[Callable[[int], int]]:
    """Start a TLS server that answers its first N connections with an internal_error alert; returns its port."""
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    openssl = shutil.which("openssl")
    assert openssl
    paths = ["-keyout", str(key), "-out", str(cert)]
    subprocess.run(  # noqa: S603
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=test", *paths],
        capture_output=True,
        check=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    listener = socket.socket()
    listener.bind((IP_HOST, 0))
    listener.listen()
    stop = threading.Event()

    def serve(alerts: int) -> None:
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            with conn:
                if alerts > 0:
                    alerts -= 1
                    conn.recv(4096)
                    conn.sendall(TLS_INTERNAL_ERROR_ALERT)
                    continue
                try:
                    context.wrap_socket(conn, server_side=True).close()
                except (ssl.SSLError, OSError):
                    continue

    def start(alerts: int) -> int:
        threading.Thread(target=serve, args=(alerts,), daemon=True).start()
        return int(listener.getsockname()[1])

    yield start
    stop.set()
    listener.close()


def test_handshake_retries_until_the_server_has_its_certificate(flaky_tls_server: Callable[[int], int]) -> None:
    port = flaky_tls_server(2)
    assert handshake_without_sni(port, timeout=10).startswith("TLSv1")


def test_handshake_gives_up_after_the_timeout_when_the_server_never_becomes_ready(
    flaky_tls_server: Callable[[int], int],
) -> None:
    port = flaky_tls_server(10_000)
    with pytest.raises(ssl.SSLError):
        handshake_without_sni(port, timeout=1)
