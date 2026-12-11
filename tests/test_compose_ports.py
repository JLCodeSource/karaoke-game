"""docker-compose.yml's host ports: the defaults are the live stack's, and every one can be moved by the environment.

The e2e step of scripts/test-changed.sh starts its own stack beside the live one, so it must be able to publish on other ports.
"""

import re
import subprocess

import pytest

from tests.compose_support import ROOT, e2e_config, environ_without, stack_environment
from tests.script_support import script_function

LIB = ROOT / "scripts" / "test-changed-lib.sh"
LIVE_PORTS = {
    "redpanda": {18081, 18082, 19092, 19644},
    "console": {8080},
    "minio": {9000, 9001},
    "separation-service": {5002},
    "notes-service": {5003},
    "karaoke-app": {8000},
}  # fmt: skip
# caddy is a profile service, already moved by HTTPS_PORT and HTTP_PORT


def compose_config(**env: str) -> dict[str, dict[str, object]]:
    services: dict[str, dict[str, object]] = e2e_config(environ_without("HOST_PORT_") | env)  # type: ignore[assignment]
    return services


def published(services: dict[str, dict[str, object]]) -> dict[str, set[int]]:
    ports: dict[str, set[int]] = {}
    for name, service in services.items():
        entries = service.get("ports", [])
        assert isinstance(entries, list)
        if entries:
            ports[name] = {int(entry["published"]) for entry in entries}
    return ports


def sh(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", "-c", f'source "{LIB}"; {script}'],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, env=stack_environment(), check=True,
    )  # fmt: skip


def test_the_defaults_publish_the_ports_the_live_stack_uses() -> None:
    assert published(compose_config()) == LIVE_PORTS


def test_every_published_port_moves_with_the_environment() -> None:
    moved = {name: {port + 20000 for port in ports} for name, ports in LIVE_PORTS.items()}
    env = {
        "HOST_PORT_KAFKA": "39092", "HOST_PORT_SCHEMA": "38081", "HOST_PORT_PROXY": "38082", "HOST_PORT_ADMIN": "39644",
        "HOST_PORT_CONSOLE": "28080", "HOST_PORT_MINIO": "29000", "HOST_PORT_MINIO_CONSOLE": "29001",
        "HOST_PORT_SEPARATION": "25002", "HOST_PORT_NOTES": "25003", "HOST_PORT_API": "28000",
    }  # fmt: skip
    assert published(compose_config(**env)) == moved


def test_redpanda_listens_on_and_advertises_the_moved_ports() -> None:
    """Clients are told the external address, so it must be the published port, not the default."""
    command = " ".join(str(c) for c in compose_config(HOST_PORT_KAFKA="39092")["redpanda"]["command"])  # type: ignore[attr-defined]
    assert "external://0.0.0.0:39092" in command
    assert "external://localhost:39092" in command
    assert "19092" not in command


def test_e2e_ports_picks_free_distinct_ports_and_points_the_tests_at_them() -> None:
    out = sh('e2e_ports; env | grep -E "^(HOST_PORT_|E2E_|HTTPS?_PORT=)" | sort').stdout
    env = dict(line.split("=", 1) for line in out.splitlines())
    host = {k: int(v) for k, v in env.items() if k.startswith("HOST_PORT_")}
    assert len(host) == 10
    assert len(set(host.values())) == len(host)
    taken = {port for ports in LIVE_PORTS.values() for port in ports}
    assert not taken & set(host.values())
    assert env["E2E_API_URL"] == f"http://localhost:{host['HOST_PORT_API']}"
    assert env["E2E_BROKER"] == f"localhost:{host['HOST_PORT_KAFKA']}"
    assert env["E2E_MINIO_ENDPOINT"] == f"localhost:{host['HOST_PORT_MINIO']}"
    assert env["E2E_SEPARATION_PORT"] == str(host["HOST_PORT_SEPARATION"])
    assert env["E2E_NOTES_PORT"] == str(host["HOST_PORT_NOTES"])
    # Caddy's two ports (the https profile), for the MCP server's test: free, and none of the others
    caddy = {int(env["HTTPS_PORT"]), int(env["HTTP_PORT"])}
    assert len(caddy) == 2
    assert not caddy & (taken | set(host.values()))
    assert env["E2E_MCP_URL"] == f"https://localhost:{env['HTTPS_PORT']}/mcp"


def e2e_step() -> str:
    """The bodies of the functions that run the e2e section: bringing a stack up, then the tests against it."""
    return script_function("e2e_stack_up") + script_function("e2e_section")


def test_the_e2e_step_chooses_its_ports_before_it_starts_the_stack() -> None:
    step = e2e_step()
    assert re.search(r"^\s*e2e_ports$", step, re.MULTILINE)
    assert step.index("e2e_ports") < step.index('"${COMPOSE[@]}" up')


@pytest.mark.parametrize("name", ["E2E_SEPARATION_PORT", "E2E_NOTES_PORT"])
def test_the_health_smoke_test_reads_its_ports_from_the_environment(name: str) -> None:
    assert name in (ROOT / "tests" / "e2e" / "test_pipeline.py").read_text()


def test_the_e2e_step_waits_for_redpanda_before_the_tests_start() -> None:
    """The app's /health says nothing about the broker: Redpanda can be up late or have died at startup."""
    step = e2e_step()
    assert "wait_for Redpanda" in step
    wait = step.index("wait_for Redpanda")
    assert "rpk cluster health -X admin.tls.enabled=true -X admin.tls.ca=/tls/ca.pem" in step[:wait]
    assert wait < step.index("pytest -m e2e")


def test_the_e2e_step_waits_for_the_external_kafka_listener_before_the_tests_start() -> None:
    """The tests bootstrap from the published host port (E2E_BROKER), which Docker accepts on before Redpanda listens."""
    step = e2e_step()
    assert "kafka_ready.py" in step
    wait = step.index("kafka_ready.py")
    assert '"$E2E_BROKER"' in step[wait : wait + 80]
    assert wait < step.index("pytest -m e2e")


def test_the_e2e_step_starts_caddy_and_the_mcp_server_and_takes_them_down_again() -> None:
    """COMPOSE_PROFILES, exported before `up`, also reaches the clean-up's `down -v`: a profile service left out of it
    would outlive the run."""
    step = e2e_step()
    match = re.search(r"^\s*export COMPOSE_PROFILES=(\S+)$", step, re.MULTILINE)
    assert match, "the e2e step does not export COMPOSE_PROFILES"
    assert set(match[1].split(",")) == {"https", "mcp"}
    up = step.index('"${COMPOSE[@]}" up')
    assert match.start() < up
    assert "caddy" in step[up : step.index("\n", up)]
    assert "mcp-service" in step[up : step.index("\n", up)]
