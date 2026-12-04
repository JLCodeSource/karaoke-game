"""ops/Caddyfile: HTTPS must work for a phone opening the game by a LAN IP address (browsers send no SNI for those)."""

import http.client
import re
import socket
import ssl
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.compose_support import module_constants

ROOT = Path(__file__).resolve().parent.parent
IP_HOST = "127.0.0.1"
RETRY_INTERVAL = 0.25
MIB = 1024 * 1024
HTTP_OK = 200
HTTP_REDIRECT = 308
PUBLIC_HTTPS_PORT = 9443  # the port the stack publishes HTTPS on (HTTPS_PORT), which is not the container's own 443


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


def handshake_without_sni(port: int) -> str:
    """Complete a TLS handshake the way a browser does for an IP literal (no SNI); returns the negotiated version."""
    with (
        socket.create_connection((IP_HOST, port), timeout=5) as raw,
        untrusting_context().wrap_socket(raw, server_hostname=None) as tls,
    ):
        return tls.version() or ""


def caddy_ready(log: str) -> bool:
    """Caddy serves its configuration before the certificate for the IP exists; a handshake then gets an alert."""
    return "serving initial configuration" in log and "certificate obtained successfully" in log


def wait_until_ready(container: str, timeout: float = 30) -> None:
    """Block until Caddy has served its configuration and obtained its certificate (it logs to stderr)."""
    deadline = time.monotonic() + timeout
    while not caddy_ready(docker("logs", container).stderr):
        assert time.monotonic() < deadline, f"{container} never became ready"
        time.sleep(RETRY_INTERVAL)


def start_caddy(name: str, published: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run Caddy detached from ops/Caddyfile, publishing `published` (``127.0.0.1:<port>:<container port>``)."""
    settings = {"KARAOKE_HOST": IP_HOST, "CADDY_TLS": "internal", **env}
    return docker(
        *("run", "-d", "--rm", "--label", "karaoke-test", "--name", name, "-p", published),
        *(arg for key, value in settings.items() for arg in ("-e", f"{key}={value}")),
        *("-v", f"{ROOT / 'ops' / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", caddy_image()),
    )


CONFIG_SERVED = '{"level":"info","ts":1796140675.4851668,"msg":"serving initial configuration"}\n'
CERT_BEING_OBTAINED = (
    '{"level":"info","ts":1796140675.2607424,"logger":"tls.obtain","msg":"obtaining certificate","identifier":"127.0.0.1"}\n'
)
CERT_OBTAINED = (
    '{"level":"info","ts":1796140675.7739022,"logger":"tls.obtain",'
    '"msg":"certificate obtained successfully","identifier":"127.0.0.1","issuer":"local"}\n'
)


def test_caddy_is_not_ready_while_it_serves_its_configuration_but_has_no_certificate_yet() -> None:
    """Caddy logs 'serving initial configuration' about 0.3 s before it has issued the certificate for the IP."""
    assert not caddy_ready(CERT_BEING_OBTAINED + CONFIG_SERVED)


def test_caddy_is_ready_once_it_has_obtained_the_certificate_and_serves_its_configuration() -> None:
    assert caddy_ready(CERT_BEING_OBTAINED + CONFIG_SERVED + CERT_OBTAINED)


@pytest.fixture
def caddy_on_ip() -> Iterator[int]:
    """Caddy started from ops/Caddyfile with KARAOKE_HOST set to an IP address; yields its HTTPS port."""
    require_docker()
    port = free_port()
    name = f"caddyfile-test-{uuid.uuid4().hex[:8]}"
    upstreams = {"KARAOKE_UPSTREAM": "127.0.0.1:5000", "KARAOKE_MCP_UPSTREAM": "127.0.0.1:5001"}
    started = start_caddy(name, f"{IP_HOST}:{port}:443", upstreams)
    assert started.returncode == 0, started.stderr
    # Stand-ins for the app (port 5000) and the MCP server (5001) inside Caddy's own network namespace: the headers
    # only appear on answers that came from an upstream, not on Caddy's own 502 error page
    stand_ins = [
        docker(
            *("run", "-d", "--rm", "--label", "karaoke-test", "--name", f"{name}-{role}", "--network", f"container:{name}"),
            caddy_image(),
            *("caddy", "respond", "--listen", f":{listen}", role),
        )
        for role, listen in (("app", 5000), ("mcp", 5001))
    ]
    try:
        for stand_in in stand_ins:
            assert stand_in.returncode == 0, stand_in.stderr
        wait_until_ready(name)
        yield port
    finally:
        docker("rm", "-f", "-v", name, f"{name}-app", f"{name}-mcp")


def test_https_handshake_without_sni_succeeds_on_an_ip_host(caddy_on_ip: int) -> None:
    assert handshake_without_sni(caddy_on_ip).startswith("TLSv1")


SETTINGS = ROOT / "karaoke_app" / "settings.py"


def caddyfile() -> str:
    return (ROOT / "ops" / "Caddyfile").read_text()


BODY_LIMIT = ROOT / "karaoke_app" / "body_limit.py"


def caddy_size_in_bytes(size: str) -> int:
    """A Caddy size such as 302MiB (binary) or 316669952 (bytes); decimal units like MB are not accepted here."""
    match = re.fullmatch(r"(\d+)(MiB|KiB|GiB)?", size)
    assert match, f"{size}: use MiB or a plain byte count, so the figure is the one the app uses"
    return int(match[1]) * {"KiB": 1024, "MiB": MIB, "GiB": 1024 * MIB, None: 1}[match[2]]


def test_the_app_route_caps_the_request_body_at_the_song_upload_cap() -> None:
    """The same total as the app's own body limit (body_limit.body_cap) with every setting at its default.

    Three audio parts, the manifest and lyrics with the form framing, and the optional cover. If the app's cap or
    one of its defaults changes, this fails until Caddy's max_size follows.
    """
    match = re.search(r"request_body\s*\{\s*max_size\s+(\S+)\s*\}", caddyfile())
    assert match, "no request_body { max_size } in ops/Caddyfile"
    defaults, limits = module_constants(SETTINGS), module_constants(BODY_LIMIT)
    song_upload_cap = (
        3 * defaults["DEFAULT_MAX_UPLOAD_MB"] * MIB + limits["SONG_UPLOAD_EXTRA"] + defaults["DEFAULT_MAX_COVER_BYTES"]
    )
    assert caddy_size_in_bytes(match[1]) == song_upload_cap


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


def https_get(port: int, path: str = "/") -> tuple[dict[str, str], str]:
    """Response headers and body of GET ``path`` over HTTPS (Caddy's own CA is not trusted here).

    The fixture yields once Caddy has its certificate, so only the stand-ins can still be starting: until one listens,
    Caddy answers 502 with no headers.
    """
    context = untrusting_context()
    deadline = time.monotonic() + 30
    while True:
        conn = http.client.HTTPSConnection(IP_HOST, port, context=context, timeout=10)
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read().decode()
        if response.status == HTTP_OK:
            return {name.lower(): value for name, value in response.getheaders()}, body
        assert time.monotonic() < deadline, "Caddy never answered 200"
        time.sleep(RETRY_INTERVAL)


def https_headers(port: int) -> dict[str, str]:
    """Response headers of GET / over HTTPS."""
    return https_get(port)[0]


def test_mcp_requests_go_to_the_mcp_server_under_the_apps_headers(caddy_on_ip: int) -> None:
    """The MCP server publishes no port: Caddy is its only way in, with the same policy and headers as the app."""
    headers, body = https_get(caddy_on_ip, "/mcp")
    assert body == "mcp"
    assert headers["content-security-policy"] == csp_policy()
    assert headers["x-frame-options"] == "SAMEORIGIN"
    assert headers["x-content-type-options"] == "nosniff"
    assert "server" not in headers
    assert https_get(caddy_on_ip, "/")[1] == "app"


def test_responses_carry_the_security_headers_and_hide_the_server(caddy_on_ip: int) -> None:
    headers = https_headers(caddy_on_ip)
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "same-origin"
    assert headers["strict-transport-security"].startswith("max-age=")
    assert "server" not in headers


CSP_FILE = ROOT / "frontend" / "e2e" / "csp.txt"  # the policy the browser tests serve the pages under


def csp_policy() -> str:
    return CSP_FILE.read_text().strip()


def csp_directives(policy: str) -> dict[str, list[str]]:
    """``a 'self'; b x y`` as ``{"a": ["'self'"], "b": ["x", "y"]}``."""
    parts = [part.split() for part in policy.split(";") if part.strip()]
    return {name: sources for name, *sources in parts}


def test_the_policy_allows_no_inline_or_eval_script() -> None:
    directives = csp_directives(csp_policy())
    scripts = directives["script-src"]
    assert "'self'" in scripts
    assert not {"'unsafe-inline'", "'unsafe-eval'", "*", "https:", "http:", "data:"} & set(scripts)
    assert directives["default-src"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]


def test_the_policy_lets_only_the_same_origin_frame_the_player() -> None:
    """TV mode frames the player on the same origin, so 'self'; any other site is refused."""
    assert csp_directives(csp_policy())["frame-ancestors"] == ["'self'"]


def test_the_pages_have_no_inline_script_or_event_handler_attribute() -> None:
    """A strict script-src means every script is a module file and every handler is attached from one."""
    for page in sorted((ROOT / "frontend").glob("*.html")):
        html = page.read_text()
        inline = re.findall(r"<script(?![^>]*\ssrc=)[^>]*>", html)
        handlers = re.findall(r"<[^>]+\son[a-z]+\s*=", html)
        assert not inline, f"{page.name} has an inline script"
        assert not handlers, f"{page.name} has an inline event handler"


def test_responses_carry_the_content_security_policy_and_forbid_framing(caddy_on_ip: int) -> None:
    headers = https_headers(caddy_on_ip)
    assert headers["content-security-policy"] == csp_policy()
    assert headers["x-frame-options"] == "SAMEORIGIN"


def test_caddy_tells_the_app_the_client_address_in_x_forwarded_for() -> None:
    """uvicorn (trusting only Caddy) reads the player's own address from here; the header is set, never passed on."""
    block = re.search(r"reverse_proxy\s+\S+\s*\{(?P<body>.*?)\n\t\}", caddyfile(), re.DOTALL)
    assert block, "no reverse_proxy block in ops/Caddyfile"
    assert re.search(r"^\s*header_up\s+X-Forwarded-For\s+\{remote_host\}\s*$", block["body"], re.MULTILINE)


@pytest.fixture
def caddy_http_port() -> Iterator[int]:
    """Caddy started from ops/Caddyfile with its plain-HTTP side published; yields that port."""
    require_docker()
    port = free_port()
    name = f"caddyfile-redirect-{uuid.uuid4().hex[:8]}"
    started = start_caddy(name, f"{IP_HOST}:{port}:80", {"HTTPS_PORT": str(PUBLIC_HTTPS_PORT)})
    try:
        assert started.returncode == 0, started.stderr
        wait_until_ready(name)
        yield port
    finally:
        docker("rm", "-f", "-v", name)


def test_http_redirects_to_https_on_the_published_port(caddy_http_port: int) -> None:
    """Without the port a phone sent from http://<LAN>:8088/ landed on https://<LAN>/, where nothing listens."""
    conn = http.client.HTTPConnection(IP_HOST, caddy_http_port, timeout=10)
    conn.request("GET", "/remote.html?x=1")
    response = conn.getresponse()
    assert response.status in (301, 302, 307, HTTP_REDIRECT)
    assert response.getheader("Location") == f"https://{IP_HOST}:{PUBLIC_HTTPS_PORT}/remote.html?x=1"
