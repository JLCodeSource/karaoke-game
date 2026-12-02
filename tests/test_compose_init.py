"""The `init` service: a fresh clone starts with `docker compose up -d --build`, so something must own the data folders
and make the broker's certificate first (ops/init-data.sh)."""

import re

import pytest

from tests.compose_support import ROOT, base_resolved, e2e_resolved, mounts_of, stack_environment
from tests.test_compose_security import FILES, Services, compose_services

DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


@pytest.fixture(params=["base", "e2e"])
def services(request: pytest.FixtureRequest) -> Services:
    return compose_services(files=FILES[:1]) if request.param == "base" else compose_services()


def init_of(services: Services) -> dict[str, object]:
    assert "init" in services, "docker-compose.yml has no init service"
    return services["init"]


def test_there_is_an_init_service_that_runs_the_script_once(services: Services) -> None:
    init = init_of(services)
    assert init["entrypoint"] == ["/bin/sh", "/ops/init-data.sh"]
    assert init["restart"] == "no"


def test_every_other_service_waits_for_it_to_finish_successfully(services: Services) -> None:
    others = [name for name in services if name != "init"]
    assert others
    for name in others:
        condition = services[name].get("depends_on", {})
        assert isinstance(condition, dict), name
        assert condition.get("init", {}).get("condition") == "service_completed_successfully", name  # type: ignore[attr-defined]


def test_init_has_the_least_it_needs_to_chown_and_write(services: Services) -> None:
    """Root, because it hands folders to another user, with only the capabilities that takes, and a read-only root."""
    init = init_of(services)
    assert init["user"] == "0:0"
    assert init["cap_drop"] == ["ALL"]
    assert sorted(init["cap_add"]) == ["CHOWN", "DAC_OVERRIDE", "FOWNER"]  # type: ignore[arg-type]
    assert init["security_opt"] == ["no-new-privileges:true"]
    assert init["read_only"] is True


def test_init_runs_an_image_that_is_already_in_the_stack_pinned_by_digest(services: Services) -> None:
    """It needs openssl for the certificate: the broker's image has it, and is pulled anyway."""
    image = str(init_of(services)["image"])
    assert DIGEST.search(image)
    assert image == services["redpanda"]["image"]


def test_init_mounts_the_data_folders_the_unprivileged_images_write() -> None:
    mounts = mounts_of(compose_services(files=FILES[:1])["init"])
    assert {t for t in mounts if t.startswith("/data/")} == {"/data/minio", "/data/caddy", "/data/backups"}
    assert str(mounts["/data/minio"]["source"]).endswith("/data/minio")
    assert str(mounts["/tls"]["source"]).endswith("/data/redpanda-tls")
    assert mounts["/ops/init-data.sh"]["read_only"] is True
    assert mounts["/ops/redpanda-tls.sh"]["read_only"] is True


def test_init_fills_the_volume_the_clients_read_the_ca_from(services: Services) -> None:
    mount = mounts_of(init_of(services), "volume")["/ca"]
    assert mount["source"] == "redpanda-ca"
    assert not mount.get("read_only")


def test_the_folders_it_owns_move_with_the_environment() -> None:
    env = {
        "MINIO_DATA_DIR": "/srv/minio",
        "CADDY_DATA_DIR": "/srv/caddy",
        "BACKUP_DATA_DIR": "/srv/b",
        "REDPANDA_TLS_DIR": "/srv/t",
    }
    moved: Services = base_resolved(stack_environment(**env))["services"]  # type: ignore[assignment]
    mounts = mounts_of(moved["init"])
    assert [mounts[t]["source"] for t in ("/data/minio", "/data/caddy", "/data/backups", "/tls")] == [
        "/srv/minio", "/srv/caddy", "/srv/b", "/srv/t",
    ]  # fmt: skip


def test_it_is_given_the_user_the_images_run_as() -> None:
    init = base_resolved(stack_environment(DATA_UID="1234", DATA_GID="5678"))["services"]["init"]
    assert init["environment"] == {"DATA_UID": "1234", "DATA_GID": "5678"}  # type: ignore[index]


def test_the_e2e_stack_runs_it_without_touching_the_worktree() -> None:
    """The e2e run keeps its data in named volumes, so its init only has the certificate folder to look after."""
    e2e: Services = e2e_resolved(stack_environment(REDPANDA_TLS_DIR="/nonexistent/tls"))["services"]  # type: ignore[assignment]
    mounts = mounts_of(init_of(e2e))
    assert not [m["source"] for m in mounts.values() if str(m["source"]).startswith(str(ROOT / "data"))]
