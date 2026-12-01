"""ops/Caddyfile: HTTPS must work for a phone opening the game by a LAN IP address (browsers send no SNI for those)."""

import http.client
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


def require_docker() -> None:
    if docker("version").returncode != 0:
        pytest.skip("docker is not available")


def untrusting_context() -> ssl.SSLContext:
    """A client context that accepts any certificate: Caddy's own CA is not trusted here, only its answers are under test."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def handshake_without_sni(port: int, timeout: float = 0) -> str:
    """Complete a TLS handshake the way a browser does for an IP literal (no SNI); returns the negotiated version.

    Caddy accepts connections before it has issued its internal certificate for the IP and answers those with an
    internal_error alert, so a failed handshake is retried until `timeout` seconds have passed, then re-raised.
    """
    context = untrusting_context()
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


def start_caddy(name: str, published: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run Caddy detached from ops/Caddyfile, publishing `published` (``127.0.0.1:<port>:<container port>``)."""
    settings = {"KARAOKE_HOST": IP_HOST, "CADDY_TLS": "internal", **env}
    return docker(
        *("run", "-d", "--rm", "--name", name, "-p", published),
        *(arg for key, value in settings.items() for arg in ("-e", f"{key}={value}")),
        *("-v", f"{ROOT / 'ops' / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", caddy_image()),
    )


@pytest.fixture
def caddy_on_ip() -> Iterator[int]:
    """Caddy started from ops/Caddyfile with KARAOKE_HOST set to an IP address; yields its HTTPS port."""
    require_docker()
    port = free_port()
    name = f"caddyfile-test-{uuid.uuid4().hex[:8]}"
    started = start_caddy(name, f"{IP_HOST}:{port}:443", {"KARAOKE_UPSTREAM": "127.0.0.1:5000"})
    assert started.returncode == 0, started.stderr
    # A stand-in for the app on port 5000 inside Caddy's own network namespace: the headers only appear on answers
    # that came from an upstream, not on Caddy's own 502 error page
    upstream = docker(
        *("run", "-d", "--rm", "--name", f"{name}-app", "--network", f"container:{name}", caddy_image()),
        *("caddy", "respond", "--listen", ":5000", "ok"),
    )
    try:
        assert upstream.returncode == 0, upstream.stderr
        wait_until_serving(name)
        yield port
    finally:
        docker("rm", "-f", name, f"{name}-app")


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


MIB = 1024 * 1024
HTTP_OK = 200
SETTINGS = ROOT / "karaoke_app" / "settings.py"


def caddyfile() -> str:
    return (ROOT / "ops" / "Caddyfile").read_text()


def default_max_upload_mb() -> int:
    match = re.search(r"^DEFAULT_MAX_UPLOAD_MB = (\d+)$", SETTINGS.read_text(), re.MULTILINE)
    assert match
    return int(match.group(1))


def caddy_size_in_bytes(size: str) -> int:
    """A Caddy size such as 302MiB (binary) or 316669952 (bytes); decimal units like MB are not accepted here."""
    match = re.fullmatch(r"(\d+)(MiB|KiB|GiB)?", size)
    assert match, f"{size}: use MiB or a plain byte count, so the figure is the one the app uses"
    return int(match[1]) * {"KiB": 1024, "MiB": MIB, "GiB": 1024 * MIB, None: 1}[match[2]]


def test_the_app_route_caps_the_request_body_at_three_uploads_and_two_mib() -> None:
    """The same total as the app's own body limit (sec-body-limit): 3 x MAX_UPLOAD_MB + 2 MiB."""
    match = re.search(r"request_body\s*\{\s*max_size\s+(\S+)\s*\}", caddyfile())
    assert match, "no request_body { max_size } in ops/Caddyfile"
    assert caddy_size_in_bytes(match[1]) == (3 * default_max_upload_mb() + 2) * MIB


def test_caddy_serves_tls_1_2_and_1_3_only() -> None:
    assert re.search(r"protocols\s+tls1\.2\s+tls1\.3", caddyfile())


def test_caddy_accepts_the_caddyfile() -> None:
    require_docker()
    check = docker(
        *("run", "--rm", "-e", f"KARAOKE_HOST={IP_HOST}"),
        *("-v", f"{ROOT / 'ops' / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", caddy_image()),
        *("caddy", "validate", "--config", "/etc/caddy/Caddyfile"),
    )
    assert check.returncode == 0, check.stderr


def https_headers(port: int) -> dict[str, str]:
    """Response headers of GET / over HTTPS (Caddy's own CA is not trusted here)."""
    context = untrusting_context()
    deadline = time.monotonic() + 30
    while True:
        try:
            conn = http.client.HTTPSConnection(IP_HOST, port, context=context, timeout=10)
            conn.request("GET", "/")
            response = conn.getresponse()
            if response.status == HTTP_OK:  # until the stand-in app listens, Caddy answers 502 with no headers
                return {name.lower(): value for name, value in response.getheaders()}
        except (ssl.SSLError, ConnectionError):
            pass
        assert time.monotonic() < deadline, "Caddy never answered 200"
        time.sleep(RETRY_INTERVAL)


def test_responses_carry_the_security_headers_and_hide_the_server(caddy_on_ip: int) -> None:
    headers = https_headers(caddy_on_ip)
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "same-origin"
    assert headers["strict-transport-security"].startswith("max-age=")
    assert "server" not in headers


def test_caddy_tells_the_app_the_client_address_in_x_forwarded_for() -> None:
    """uvicorn (trusting only Caddy) reads the player's own address from here; the header is set, never passed on."""
    block = re.search(r"reverse_proxy\s+\S+\s*\{(?P<body>.*?)\n\t\}", caddyfile(), re.DOTALL)
    assert block, "no reverse_proxy block in ops/Caddyfile"
    assert re.search(r"^\s*header_up\s+X-Forwarded-For\s+\{remote_host\}\s*$", block["body"], re.MULTILINE)


PUBLIC_HTTPS_PORT = 9443  # the port the stack publishes HTTPS on (HTTPS_PORT), which is not the container's own 443
HTTP_REDIRECT = 308


@pytest.fixture
def caddy_http_port() -> Iterator[int]:
    """Caddy started from ops/Caddyfile with its plain-HTTP side published; yields that port."""
    require_docker()
    port = free_port()
    name = f"caddyfile-redirect-{uuid.uuid4().hex[:8]}"
    started = start_caddy(name, f"{IP_HOST}:{port}:80", {"HTTPS_PORT": str(PUBLIC_HTTPS_PORT)})
    try:
        assert started.returncode == 0, started.stderr
        wait_until_serving(name)
        yield port
    finally:
        docker("rm", "-f", name)


def test_http_redirects_to_https_on_the_published_port(caddy_http_port: int) -> None:
    """Without the port a phone sent from http://<LAN>:8180/ landed on https://<LAN>/, where nothing listens."""
    conn = http.client.HTTPConnection(IP_HOST, caddy_http_port, timeout=10)
    conn.request("GET", "/remote.html?x=1")
    response = conn.getresponse()
    assert response.status in (301, 302, 307, HTTP_REDIRECT)
    assert response.getheader("Location") == f"https://{IP_HOST}:{PUBLIC_HTTPS_PORT}/remote.html?x=1"
