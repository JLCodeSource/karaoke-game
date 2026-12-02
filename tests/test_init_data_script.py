"""ops/init-data.sh, the init service's one job: own empty data folders, make the broker's certificate if it is missing.

It runs as root in a container (docker-compose.yml, service `init`), so these tests point it at scratch folders and put
a `chown` shim and a stand-in for the certificate script first on the path, to see exactly what it asked for.
"""

import os
import subprocess
from pathlib import Path

import pytest

from tests.compose_support import ROOT

SCRIPT = ROOT / "ops" / "init-data.sh"
FOLDERS = ("minio", "caddy", "backups")


def lines_of(log: Path) -> list[str]:
    """The lines a shim wrote to LOG, none when it was never called."""
    return log.read_text().splitlines() if log.exists() else []


class Machine:
    """Scratch data folders, a shim `chown` that logs its arguments, and a stand-in `redpanda-tls.sh` that logs its own."""

    def __init__(self, tmp_path: Path) -> None:
        self.data = tmp_path / "data"
        self.tls = tmp_path / "tls"
        self.ops = tmp_path / "ops"
        self.ca = tmp_path / "ca"
        self.chown_log = tmp_path / "chown.log"
        self.tls_log = tmp_path / "tls.log"
        bin_dir = tmp_path / "bin"
        for folder in (self.data, self.tls, self.ops, self.ca, bin_dir):
            folder.mkdir()
        for name in FOLDERS:
            (self.data / name).mkdir()
        (bin_dir / "chown").write_text(f'#!/bin/sh\necho "$@" >> "{self.chown_log}"\n')
        (bin_dir / "chown").chmod(0o755)
        (self.ops / "redpanda-tls.sh").write_text(f'echo "$@" >> "{self.tls_log}"\ntouch "$1/ca.pem"\n')
        self.bin = bin_dir

    def run(self, **env: str) -> subprocess.CompletedProcess[str]:
        settings = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "INIT_DATA_DIR": str(self.data),
            "INIT_TLS_DIR": str(self.tls),
            "INIT_OPS_DIR": str(self.ops),
            "INIT_CA_DIR": str(self.ca),
            **env,
        }
        return subprocess.run(["sh", str(SCRIPT)], capture_output=True, text=True, check=False, env=settings)  # noqa: S603, S607

    def chowned(self) -> list[str]:
        return lines_of(self.chown_log)

    def tls_runs(self) -> list[str]:
        return lines_of(self.tls_log)


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def test_empty_data_folders_are_handed_to_the_unprivileged_user(machine: Machine) -> None:
    done = machine.run(DATA_UID="10001", DATA_GID="10002")
    assert done.returncode == 0, done.stderr
    assert sorted(machine.chowned()) == sorted(f"10001:10002 {machine.data / name}" for name in FOLDERS)


def test_the_default_user_is_the_one_compose_runs_the_images_as(machine: Machine) -> None:
    machine.run()
    assert all(line.startswith("10001:10001 ") for line in machine.chowned())


def test_a_folder_that_already_holds_data_is_left_alone(machine: Machine) -> None:
    """An existing install: whoever owns its data, and whatever is in it, stays as it is (ops/migrate-data-ownership.sh)."""
    (machine.data / "minio" / "some-bucket").mkdir()
    machine.run()
    assert str(machine.data / "minio") not in " ".join(machine.chowned())
    assert sorted(machine.chowned()) == sorted(f"10001:10001 {machine.data / name}" for name in FOLDERS if name != "minio")


def test_a_folder_that_does_not_exist_is_made_and_owned(machine: Machine) -> None:
    (machine.data / "caddy").rmdir()
    machine.run()
    assert (machine.data / "caddy").is_dir()
    assert f"10001:10001 {machine.data / 'caddy'}" in machine.chowned()


def test_without_a_certificate_the_script_makes_one_in_the_tls_folder(machine: Machine) -> None:
    done = machine.run()
    assert done.returncode == 0, done.stderr
    assert machine.tls_runs() == [str(machine.tls)]
    assert (machine.tls / "ca.pem").exists()


def test_an_existing_certificate_is_never_replaced(machine: Machine) -> None:
    """No --force: a running stack's CA and broker certificate stay exactly as they are."""
    (machine.tls / "ca.pem").write_text("the live CA")
    machine.run()
    assert machine.tls_runs() == []
    assert (machine.tls / "ca.pem").read_text() == "the live CA"


def test_it_never_asks_for_a_new_certificate_with_force(machine: Machine) -> None:
    machine.run()
    assert "--force" not in " ".join(machine.tls_runs())
    code = [line for line in SCRIPT.read_text().splitlines() if not line.lstrip().startswith("#")]
    assert "--force" not in " ".join(code)


def test_running_it_twice_changes_nothing_the_second_time(machine: Machine) -> None:
    machine.run()
    machine.run()
    assert machine.tls_runs() == [str(machine.tls)]  # the certificate is there now


def test_the_ca_is_copied_for_the_clients_whether_it_was_just_made_or_was_already_there(machine: Machine) -> None:
    machine.run()
    assert (machine.ca / "ca.pem").exists()  # made by the stand-in script just now
    (machine.tls / "ca.pem").write_text("rotated by hand")
    machine.run()
    assert (machine.ca / "ca.pem").read_text() == "rotated by hand"  # a certificate that was already there is published too


def test_only_the_ca_is_published_never_the_key(machine: Machine) -> None:
    (machine.tls / "broker.key").write_text("secret")
    (machine.tls / "ca.pem").write_text("the CA")
    machine.run()
    assert sorted(path.name for path in machine.ca.iterdir()) == ["ca.pem"]
