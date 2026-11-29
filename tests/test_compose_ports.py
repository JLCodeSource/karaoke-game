"""docker-compose.yml's host ports: the defaults are the live stack's, and every one can be moved by the environment.

The e2e step of scripts/test-changed.sh starts its own stack beside the live one, so it must be able to publish on other ports.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "scripts" / "test-changed-lib.sh"
SECRETS = {
    "MINIO_ROOT_USER": "u", "MINIO_ROOT_PASSWORD": "p", "MINIO_ACCESS_KEY": "u", "MINIO_SECRET_KEY": "p",
    "MINIO_ENDPOINT": "minio:9000", "MINIO_BUCKET": "b", "REDPANDA_BROKERS": "redpanda:9092",
    "KARAOKE_API_KEY": "k", "POSTGRES_PASSWORD": "p",
}  # fmt: skip
LIVE_PORTS = {
    "redpanda": {18081, 18082, 19092, 19644},
    "console": {8080},
    "minio": {9000, 9001},
    "separation-service": {5002},
    "notes-service": {5003},
    "karaoke-app": {8000},
}  # fmt: skip
# caddy is a profile service, already moved by HTTPS_PORT and HTTP_PORT


def env_without_ports(**extra: str) -> dict[str, str]:
    kept = {k: v for k, v in os.environ.items() if not k.startswith("HOST_PORT_")}
    return {**kept, **SECRETS, **extra}


def compose_config(**env: str) -> dict[str, dict[str, object]]:
    result = subprocess.run(
        ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml", "config", "--format", "json"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True, env=env_without_ports(**env),
    )  # fmt: skip
    services: dict[str, dict[str, object]] = json.loads(result.stdout)["services"]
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
        cwd=ROOT, capture_output=True, text=True, env=env_without_ports(), check=True,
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
    out = sh('e2e_ports; env | grep -E "^(HOST_PORT_|E2E_)" | sort').stdout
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


def test_the_e2e_step_chooses_its_ports_before_it_starts_the_stack() -> None:
    script = (ROOT / "scripts" / "test-changed.sh").read_text()
    step = script.index("e2e pipeline")
    assert re.search(r"^\s*e2e_ports$", script[step:], re.MULTILINE)
    assert script.index("e2e_ports", step) < script.index('"${COMPOSE[@]}" up', step)


@pytest.mark.parametrize("name", ["E2E_SEPARATION_PORT", "E2E_NOTES_PORT"])
def test_the_health_smoke_test_reads_its_ports_from_the_environment(name: str) -> None:
    assert name in (ROOT / "tests" / "e2e" / "test_pipeline.py").read_text()
