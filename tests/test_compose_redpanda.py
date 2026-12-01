"""The broker refuses clients without a login, and every client of it has one (docs/security/containers-and-network.md)."""

import os
import re
import shlex
import subprocess

import pytest

from shared.testing.servers import REDPANDA_IMAGE
from tests.compose_support import ROOT
from tests.test_compose_security import FILES, Services, compose_services, environment_of

DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
CLIENTS = ["karaoke-app", "separation-service", "notes-service"]


def base_services() -> Services:
    """The base file alone (the e2e override replaces the broker's command, so both are checked)."""
    return compose_services(files=FILES[:1])


@pytest.fixture(params=["base", "e2e"])
def services(request: pytest.FixtureRequest) -> Services:
    return base_services() if request.param == "base" else compose_services()


@pytest.mark.parametrize("name", ["redpanda", "console"])
def test_the_redpanda_images_are_pinned_by_digest(name: str) -> None:
    """`:latest` moves under a running stack's feet: a pinned digest changes only when this file does."""
    assert DIGEST.search(str(base_services()[name]["image"]))


def test_the_test_servers_run_the_same_broker_image_as_the_stack() -> None:
    assert base_services()["redpanda"]["image"] == REDPANDA_IMAGE
    script = (ROOT / "scripts" / "test-changed.sh").read_text()
    assert f"REDPANDA_IMAGE={REDPANDA_IMAGE}" in script


def test_the_broker_requires_sasl_and_starts_with_the_login_from_env(services: Services) -> None:
    redpanda = services["redpanda"]
    command = " ".join(shlex.split(" ".join(str(part) for part in redpanda["command"])))  # type: ignore[attr-defined]
    assert "redpanda.enable_sasl=true" in command
    assert "redpanda.superusers=['rp-user']" in command
    assert environment_of(redpanda)["RP_BOOTSTRAP_USER"] == "rp-user:rp-pw"


@pytest.mark.parametrize("name", CLIENTS)
def test_every_service_that_uses_the_broker_logs_in(name: str, services: Services) -> None:
    environment = environment_of(services[name])
    assert environment["REDPANDA_SASL_USER"] == "rp-user"
    assert environment["REDPANDA_SASL_PASSWORD"] == "rp-pw"  # noqa: S105 - the test login of tests/compose_support.py


def test_the_console_logs_in_with_scram(services: Services) -> None:
    config = environment_of(services["console"])["CONSOLE_CONFIG_FILE"]
    assert re.search(r"sasl:\s+enabled: true", config)
    assert "mechanism: SCRAM-SHA-256" in config
    assert 'username: "rp-user"' in config
    assert 'password: "rp-pw"' in config


def test_the_login_has_to_be_set_in_env() -> None:
    """Without it compose refuses to start the stack: an unset login must not mean an open broker."""
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", "-f", FILES[0], "config", "--quiet"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "MINIO_ROOT_USER": "u", "MINIO_ROOT_PASSWORD": "p", "POSTGRES_PASSWORD": "p"},
    )
    assert result.returncode != 0
    assert "REDPANDA_SASL" in result.stderr


def test_env_example_has_the_login() -> None:
    values = dict(re.findall(r"^(\w+)=(.*)$", (ROOT / ".env.example").read_text(), re.MULTILINE))
    assert values["REDPANDA_SASL_USER"]
    assert values["REDPANDA_SASL_PASSWORD"] in {"", "change-me-please"}
