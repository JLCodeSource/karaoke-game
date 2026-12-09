"""The broker refuses clients without a login, and every client of it has one (docs/security/containers-and-network.md)."""

import itertools
import json
import os
import re
import subprocess

import pytest

from shared.testing.servers import REDPANDA_IMAGE
from tests.compose_support import ROOT, base_resolved, mounts_of, stack_environment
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
    settings = broker_settings(services)
    assert settings["redpanda.enable_sasl"] == "true"
    assert settings["redpanda.superusers"] == "['rp-user']"
    assert environment_of(services["redpanda"])["RP_BOOTSTRAP_USER"] == "rp-user:rp-pw"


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


# TLS and HTTP login (docs/security/containers-and-network.md) ---------------------------------------------------


def broker_settings(services: Services) -> dict[str, str]:
    """The `--set key=value` options of the broker's command."""
    command = [str(part) for part in services["redpanda"]["command"]]  # type: ignore[attr-defined]
    return dict(value.split("=", 1) for flag, value in itertools.pairwise(command) if flag == "--set")


def listeners(services: Services, key: str) -> list[dict[str, object]]:
    found: list[dict[str, object]] = json.loads(broker_settings(services)[key])
    return found


@pytest.mark.parametrize("key", ["schema_registry.schema_registry_api", "pandaproxy.pandaproxy_api"])
def test_the_schema_registry_and_the_http_proxy_require_a_login_on_every_listener(key: str, services: Services) -> None:
    """The login is the broker's own (http_basic checks the SCRAM user): no listener of either is left open."""
    found = listeners(services, key)
    assert len(found) == 2  # the compose network's, and the one published on this machine
    assert {entry["authentication_method"] for entry in found} == {"http_basic"}


def test_the_registry_and_proxy_listeners_still_move_with_their_host_ports(services: Services) -> None:
    ports = {key: {entry["port"] for entry in listeners(services, key)} for key in (
        "schema_registry.schema_registry_api", "pandaproxy.pandaproxy_api")}  # fmt: skip
    assert ports == {"schema_registry.schema_registry_api": {8081, 18081}, "pandaproxy.pandaproxy_api": {8082, 18082}}


HTTP_TLS_KEYS = ["schema_registry.schema_registry_api_tls", "pandaproxy.pandaproxy_api_tls"]


@pytest.mark.parametrize("key", HTTP_TLS_KEYS)
def test_the_registry_and_proxy_serve_https_on_every_listener(key: str, services: Services) -> None:
    """Same certificate as the Kafka API (ops/redpanda-tls.sh); a listener left out would answer in plain HTTP."""
    found = listeners(services, key)
    assert {entry["name"] for entry in found} == {"internal", "external"}
    for entry in found:
        assert entry["enabled"] is True
        assert entry["cert_file"] == "/tls/broker.pem"
        assert entry["key_file"] == "/tls/broker.key"
        assert entry["require_client_auth"] is False  # the login is HTTP basic: clients have no certificate of their own


def test_the_admin_api_serves_https(services: Services) -> None:
    (entry,) = listeners(services, "redpanda.admin_api_tls")
    assert entry["enabled"] is True
    assert entry["cert_file"] == "/tls/broker.pem"
    assert entry["key_file"] == "/tls/broker.key"
    assert entry["require_client_auth"] is False


@pytest.mark.parametrize("name", [*CLIENTS])
def test_every_service_reaches_the_registry_over_https(name: str, services: Services) -> None:
    assert environment_of(services[name])["SCHEMA_REGISTRY_URL"] == "https://redpanda:8081"


def test_the_console_reaches_the_registry_and_admin_api_over_https_trusting_the_ca(services: Services) -> None:
    config = environment_of(services["console"])["CONSOLE_CONFIG_FILE"]
    assert 'urls: ["https://redpanda:8081"]' in config
    assert 'urls: ["https://redpanda:9644"]' in config
    assert "http://redpanda" not in config
    assert re.search(r"schemaRegistry:(?:.|\n)*?tls:\s+enabled: true\s+caFilepath: /tls/ca.pem", config)
    assert re.search(r"adminApi:(?:.|\n)*?tls:\s+enabled: true\s+caFilepath: /tls/ca.pem", config)


def test_env_example_points_the_registry_at_https() -> None:
    values = dict(re.findall(r"^(\w+)=(.*)$", (ROOT / ".env.example").read_text(), re.MULTILINE))
    assert values["SCHEMA_REGISTRY_URL"] == "https://redpanda:8081"


def test_the_admin_api_requires_a_login(services: Services) -> None:
    assert broker_settings(services)["redpanda.admin_api_require_auth"] == "true"


def test_the_kafka_api_is_tls_on_both_listeners(services: Services) -> None:
    found = listeners(services, "redpanda.kafka_api_tls")
    assert {entry["name"] for entry in found} == {"internal", "external"}
    for entry in found:
        assert entry["enabled"] is True
        assert entry["cert_file"] == "/tls/broker.pem"
        assert entry["key_file"] == "/tls/broker.key"
        assert entry["require_client_auth"] is False  # the login is SCRAM: clients have no certificate of their own


@pytest.mark.parametrize("client", ["schema_registry_client", "pandaproxy_client"])
def test_the_registry_and_proxy_reach_the_broker_over_tls_with_the_login(client: str, services: Services) -> None:
    """They are Kafka clients of the broker inside the same process; without this they could not connect to it at all."""
    settings = broker_settings(services)
    assert json.loads(settings[f"{client}.broker_tls"]) == {
        "enabled": True,
        "truststore_file": "/tls/ca.pem",
        "require_client_auth": False,
    }
    assert settings[f"{client}.sasl_mechanism"] == "SCRAM-SHA-256"
    assert settings[f"{client}.scram_username"] == "rp-user"
    assert settings[f"{client}.scram_password"] == "rp-pw"


def test_the_broker_mounts_its_certificate_folder_read_only(services: Services) -> None:
    mount = mounts_of(services["redpanda"])["/tls"]
    assert mount["read_only"] is True
    assert str(mount["source"]).endswith("/data/redpanda-tls")


@pytest.mark.parametrize("name", [*CLIENTS, "console"])
def test_every_client_trusts_the_ca_from_a_volume_and_never_sees_the_key(name: str, services: Services) -> None:
    """The init service copies ca.pem into the `redpanda-ca` volume. It is not a bind of the file: compose creates every
    container before init has run, and Docker makes a missing bind source a directory (or refuses it)."""
    mount = mounts_of(services[name], "volume")["/tls"]
    assert mount["source"] == "redpanda-ca"
    assert mount["read_only"] is True
    assert "/tls" not in mounts_of(services[name])  # not the folder, which holds the broker's key
    assert "/tls/ca.pem" not in mounts_of(services[name])


def test_only_the_broker_and_init_mount_the_certificate_folder() -> None:
    holders = [
        name
        for name, service in compose_services().items()
        if any("redpanda-tls" in str(m["source"]) for m in mounts_of(service).values())
    ]
    assert sorted(holders) == ["init", "redpanda"]


@pytest.mark.parametrize("name", CLIENTS)
def test_every_service_names_the_ca_it_trusts(name: str, services: Services) -> None:
    assert environment_of(services[name])["REDPANDA_TLS_CA"] == "/tls/ca.pem"


def test_the_certificate_folder_moves_with_the_environment() -> None:
    moved: Services = base_resolved(stack_environment(REDPANDA_TLS_DIR="/srv/tls"))["services"]  # type: ignore[assignment]
    assert mounts_of(moved["redpanda"])["/tls"]["source"] == "/srv/tls"


def test_the_console_trusts_the_ca_and_logs_in_to_every_api_it_uses(services: Services) -> None:
    config = environment_of(services["console"])["CONSOLE_CONFIG_FILE"]
    assert re.search(r"tls:\s+enabled: true\s+caFilepath: /tls/ca.pem", config)
    assert re.search(
        r"schemaRegistry:(?:.|\n)*?authentication:\s+basic:\s+username: \"rp-user\"\s+password: \"rp-pw\"", config
    )
    assert re.search(r"adminApi:(?:.|\n)*?authentication:\s+basic:\s+username: \"rp-user\"\s+password: \"rp-pw\"", config)


def test_env_example_documents_the_certificate_folder() -> None:
    text = (ROOT / ".env.example").read_text()
    assert re.search(r"^#? ?REDPANDA_TLS_DIR=", text, re.MULTILINE)
    assert "ops/redpanda-tls.sh" in text
