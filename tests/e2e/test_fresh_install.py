"""A fresh clone starts with `docker compose up -d --build` and nothing by hand.

Copies the working tree (what git tracks or would track, so no .env, no data) into a scratch folder, writes a throwaway
`.env` with only the secrets, and brings up the stack there under its own compose project and subnet, on free ports, with
the default data-folder user. The `init` service must hand the empty data folders to that user and make the broker's
certificate; MinIO, the broker, the catalog, the app and Caddy must come up. Bringing it up again must change nothing.
The scratch stack is removed afterwards (its folders belong to other users, so a container removes them).
"""

import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from scripts.kafka_ready import kafka_answers
from shared.testing.ports import free_ports, free_subnet

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
DATA_USER = 10001  # the default DATA_UID and DATA_GID: the test deliberately leaves them unset
SERVICES = [
    "redpanda",
    "minio",
    "postgres",
    "karaoke-app",
    "caddy",
]  # the ones a clone needs to be playable; the big images are built by the e2e pipeline
PORT_SETTINGS = [
    "HOST_PORT_KAFKA", "HOST_PORT_SCHEMA", "HOST_PORT_PROXY", "HOST_PORT_ADMIN", "HOST_PORT_CONSOLE", "HOST_PORT_MINIO",
    "HOST_PORT_MINIO_CONSOLE", "HOST_PORT_SEPARATION", "HOST_PORT_NOTES", "HOST_PORT_API", "HTTPS_PORT", "HTTP_PORT",
]  # fmt: skip
KEPT_ENVIRONMENT = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "XDG_RUNTIME_DIR", "USER", "LANG")
STARTUP_SECONDS = 240


def docker_out(*args: str) -> str:
    """The output of `docker ARGS`, which must succeed."""
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout  # noqa: S603, S607


def docker_subnets() -> list[str]:
    """The subnets docker's networks hold now (the live stack's, other runs'), which the scratch stack must not overlap."""
    networks = docker_out("network", "ls", "-q").split()
    inspected = docker_out("network", "inspect", "--format", "{{range .IPAM.Config}}{{.Subnet}} {{end}}", *networks)
    return [subnet for subnet in inspected.split() if "." in subnet]  # IPv4 only


def new_machine_environment(home: Path) -> dict[str, str]:
    """The little of this environment compose may see, with HOME a new, empty folder: no Music folder, as on a new machine."""
    home.mkdir()
    environment = {k: v for k, v in os.environ.items() if k in KEPT_ENVIRONMENT}
    environment.setdefault("DOCKER_CONFIG", str(Path.home() / ".docker"))  # docker's own settings stay where they are
    return environment | {"HOME": str(home)}


class Clone:
    """A scratch copy of the repository with its own compose project, ports, subnet and .env."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()
        self.project = f"karaoke-fresh-{uuid.uuid4().hex[:8]}"
        self.ports = dict(zip(PORT_SETTINGS, free_ports(len(PORT_SETTINGS)), strict=True))
        self.subnet = free_subnet(docker_subnets())
        self.environment = new_machine_environment(root.parent / "home")
        self._copy_tree()
        self._write_env()

    def _copy_tree(self) -> None:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
            cwd=ROOT, capture_output=True, check=True,
        ).stdout.split(b"\0")  # fmt: skip
        for name in filter(None, (item.decode() for item in listed)):
            source = ROOT / name
            if source.is_file():
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, self.root / name)
        # compose reads this file by itself, so the command under test is the plain `docker compose up -d --build`
        (self.root / "docker-compose.override.yml").write_text(
            'services:\n  karaoke-app:\n    build:\n      args:\n        RUN_TESTS: "0"\n'
        )

    def _write_env(self) -> None:
        text = (self.root / ".env.example").read_text()
        secret = secrets.token_hex(12)
        values = {
            "REDPANDA_SASL_PASSWORD": secrets.token_hex(24),
            "POSTGRES_PASSWORD": secrets.token_hex(24),
            "KARAOKE_API_KEY": secrets.token_hex(24),
            "MINIO_ROOT_PASSWORD": secret,
            "MINIO_SECRET_KEY": secret,
            "COMPOSE_SUBNET": self.subnet,
            **{name: str(port) for name, port in self.ports.items()},
        }
        for name, value in values.items():
            text, replaced = re.subn(rf"^{name}=.*$", f"{name}={value}", text, flags=re.MULTILINE)
            if not replaced:  # .env.example does not list every setting (the ports): append it
                text += f"\n{name}={value}\n"
        (self.root / ".env").write_text(text)

    def compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(  # noqa: S603
            ["docker", "compose", "-p", self.project, "--profile", "https", *args],  # noqa: S607
            cwd=self.root, env=self.environment, capture_output=True, text=True, check=False, timeout=1500,
        )  # fmt: skip
        if check and done.returncode != 0:
            pytest.fail(f"docker compose {' '.join(args)} failed ({done.returncode}):\n{done.stderr[-3000:]}")
        return done

    def remove(self) -> None:
        self.compose("down", "-v", "--remove-orphans", check=False)
        image = re.search(
            r"image: (docker\.redpanda\.com/redpandadata/redpanda@sha256:\w+)", (ROOT / "docker-compose.yml").read_text()
        )
        assert image
        # the data folders belong to uid 10001, postgres and the broker: only a root container can remove them
        remove = ["docker", "run", "--rm", "--user", "0", "--entrypoint", "rm", "-v", f"{self.root}:/s"]
        subprocess.run([*remove, image[1], "-rf", "/s/data"], check=False, capture_output=True)  # noqa: S603
        shutil.rmtree(self.root, ignore_errors=True)


@pytest.fixture
def clone(tmp_path: Path) -> Iterator[Clone]:
    made = Clone(tmp_path / "karaoke-game")
    yield made
    made.remove()


def wait_for(what: str, check: Callable[[], bool], seconds: int = STARTUP_SECONDS) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (OSError, httpx.HTTPError, subprocess.SubprocessError):
            pass  # not up yet
        time.sleep(2)
    pytest.fail(f"{what} did not become ready in {seconds}s")


def wait_for_the_app(clone: Clone) -> None:
    url = f"http://localhost:{clone.ports['HOST_PORT_API']}/health"
    wait_for("the app", lambda: httpx.get(url, timeout=3).status_code == 200)


def owner_of(path: Path) -> int:
    return path.stat().st_uid


def test_a_fresh_clone_comes_up_healthy_with_no_manual_step(clone: Clone) -> None:
    clone.compose("up", "-d", "--build", *SERVICES)
    ports = clone.ports

    def init_succeeded() -> bool:
        listing = clone.compose("ps", "-a", "--format", "{{.Service}} {{.State}} {{.ExitCode}}", "init").stdout
        return "init exited 0" in listing

    wait_for("the init service", init_succeeded)
    data = clone.root / "data"
    assert [owner_of(data / name) for name in ("minio", "caddy", "backups")] == [DATA_USER] * 3
    ca = data / "redpanda-tls" / "ca.pem"
    assert ca.is_file()

    wait_for_the_app(clone)
    wait_for(
        "MinIO", lambda: httpx.get(f"http://localhost:{ports['HOST_PORT_MINIO']}/minio/health/live", timeout=3).is_success
    )
    wait_for("the broker", lambda: kafka_answers("localhost", ports["HOST_PORT_KAFKA"], ca_file=str(ca)))
    running = clone.compose("ps", "--format", "{{.Service}} {{.State}}").stdout.splitlines()
    assert sorted(line for line in running if line.endswith(" running")) == sorted(f"{name} running" for name in SERVICES)


def test_bringing_it_up_again_changes_nothing(clone: Clone) -> None:
    """An existing install: the certificate is never replaced, and data that is there stays with its owner."""
    clone.compose("up", "-d", "--build", *SERVICES)
    data = clone.root / "data"
    wait_for_the_app(clone)
    ca_before = (data / "redpanda-tls" / "ca.pem").read_bytes()
    minio_entries = sorted(path.name for path in (data / "minio").iterdir())
    assert minio_entries, "MinIO wrote nothing into its folder"
    clone.compose("up", "-d", *SERVICES)
    assert (data / "redpanda-tls" / "ca.pem").read_bytes() == ca_before
    assert sorted(path.name for path in (data / "minio").iterdir()) == minio_entries
    assert owner_of(data / "minio") == DATA_USER
