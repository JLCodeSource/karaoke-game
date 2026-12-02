"""MinIO, Caddy and the Postgres backup run as an unprivileged user with no capabilities (docs/security/)."""

import re

import pytest

from tests.compose_support import ROOT, e2e_config, e2e_volumes, stack_environment
from tests.test_compose_security import compose_services, writable_mounts

THIRD_PARTY = ["minio", "caddy", "postgres-backup"]
DEFAULT_UID = "10001"


def owner(user: object) -> tuple[str, str]:
    uid, gid = str(user).split(":")
    return uid, gid


@pytest.mark.parametrize("name", THIRD_PARTY)
def test_the_container_runs_as_a_numeric_unprivileged_user(name: str) -> None:
    uid, gid = owner(compose_services()[name].get("user", "0:0"))
    assert uid.isdigit()
    assert int(uid) >= 1000
    assert gid.isdigit()
    assert int(gid) >= 1000


@pytest.mark.parametrize("name", THIRD_PARTY)
def test_the_container_drops_every_capability_and_cannot_gain_privileges(name: str) -> None:
    service = compose_services()[name]
    assert service.get("cap_drop") == ["ALL"]
    assert service.get("security_opt") == ["no-new-privileges:true"]


def test_the_user_is_one_id_for_the_data_folders_and_can_be_changed_in_env() -> None:
    env = stack_environment(DATA_UID="1234", DATA_GID="4321", COMPOSE_PROFILES="https")
    services = e2e_config(env)
    assert {services[name].get("user") for name in THIRD_PARTY} == {"1234:4321"}  # type: ignore[comparison-overlap]
    assert {services[name].get("user") for name in THIRD_PARTY} != {f"{DEFAULT_UID}:{DEFAULT_UID}"}  # type: ignore[comparison-overlap]


def test_caddy_binds_ports_80_and_443_without_a_capability() -> None:
    """A non-root process may not listen below 1024 unless the container's namespace says so: the sysctl is cheaper
    than a capability, and no-new-privileges would stop a file capability on the binary from working anyway."""
    sysctls = compose_services()["caddy"].get("sysctls", {})
    assert isinstance(sysctls, dict)
    assert str(sysctls.get("net.ipv4.ip_unprivileged_port_start")) == "0"


def test_caddy_has_a_writable_config_folder_beside_its_data() -> None:
    """The image's /config is root's: Caddy saves its autosave there, so the unprivileged user gets a tmpfs."""
    assert "/config" in writable_mounts(compose_services()["caddy"])


@pytest.mark.parametrize("name", ["minio", "postgres-backup"])
def test_the_e2e_volumes_belong_to_the_unprivileged_user(name: str) -> None:
    """A new named volume is root's: without uid/gid options the unprivileged user could not write to it."""
    env = stack_environment()
    service = e2e_config(env)[name]
    uid, gid = owner(service["user"])  # type: ignore[arg-type]
    volumes = e2e_volumes(env)
    for volume in service["volumes"]:
        if volume["type"] != "volume":
            continue
        options = volumes[volume["source"]]["driver_opts"]["o"]
        assert re.search(rf"\buid={uid}\b", options)
        assert re.search(rf"\bgid={gid}\b", options)


def test_env_example_documents_the_data_user() -> None:
    text = (ROOT / ".env.example").read_text()
    assert re.search(r"^DATA_UID=", text, re.MULTILINE)
    assert re.search(r"^DATA_GID=", text, re.MULTILINE)
