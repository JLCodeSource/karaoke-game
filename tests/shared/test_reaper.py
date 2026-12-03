"""The reaper (shared/testing/reaper.py) removes the test servers a run left behind: those whose owner died, and any older
than the age limit, with their volumes. It never touches a container without the karaoke-test label (the game's own
compose stack, other projects) and never removes a volume by itself, so named volumes are safe.

docker is a fake on PATH that answers ``ps`` and ``inspect`` from a list of containers and records every call.
"""

import json
import os
import subprocess
import sys
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shared.testing import reaper

FAKE_DOCKER = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys

    args = sys.argv[1:]
    with open(os.environ["DOCKER_LOG"], "a") as log:
        log.write(json.dumps(args) + "\\n")
    if os.environ.get("DOCKER_DOWN"):
        sys.exit("Cannot connect to the Docker daemon")
    containers = json.load(open(os.environ["DOCKER_CONTAINERS"]))
    if args[0] == "ps":
        wanted = [arg.split("=", 1)[1] for prev, arg in zip(args, args[1:]) if prev == "--filter" and arg.startswith("label=")]
        if os.environ.get("DOCKER_IGNORES_FILTERS"):
            wanted = []
        print("\\n".join(c["Id"] for c in containers if all(w in (c["Config"]["Labels"] or {}) for w in wanted)))
    elif args[0] == "inspect":
        print(json.dumps([c for c in containers if c["Id"] in args[1:]]))
    """
)


class Docker:
    """The fake docker's containers (written before each run) and the calls it received."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        bin_dir = folder / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").write_text(FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        self.log = folder / "docker.log"
        self.state = folder / "containers.json"
        self.containers: list[dict[str, object]] = []
        monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
        monkeypatch.setenv("DOCKER_LOG", str(self.log))
        monkeypatch.setenv("DOCKER_CONTAINERS", str(self.state))

    def add(self, name: str, *, age: timedelta = timedelta(minutes=5), labels: dict[str, str] | None = None) -> None:
        created = (datetime.now(UTC) - age).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")  # docker's own form
        config = {"Labels": labels}
        self.containers.append({"Id": f"id-{name}", "Name": f"/{name}", "Created": created, "Config": config})
        self.state.write_text(json.dumps(self.containers))

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def removed(self) -> list[str]:
        return [arg for call in self.calls() if call[0] == "rm" for arg in call[1:] if not arg.startswith("-")]


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Docker:
    fake = Docker(tmp_path, monkeypatch)
    fake.state.write_text("[]")
    return fake


def owned_by(pid: int, pidns: str | None = None) -> dict[str, str]:
    return {"karaoke-test": "", "karaoke-test.pid": str(pid), "karaoke-test.pidns": pidns or os.readlink("/proc/self/ns/pid")}


def dead_pid() -> int:
    """A pid that just exited (and was reaped by us, so it is free)."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])  # noqa: S603 - our own interpreter, no input
    child.wait()
    return child.pid


def test_a_server_whose_owner_died_is_removed_with_its_volumes(docker: Docker) -> None:
    docker.add("karaoke-test-minio-1", labels=owned_by(dead_pid()))
    assert reaper.reap() == ["karaoke-test-minio-1"]
    assert ["rm", "-f", "-v", "id-karaoke-test-minio-1"] in docker.calls()


def test_a_server_whose_owner_is_running_is_kept(docker: Docker) -> None:
    docker.add("karaoke-test-minio-1", labels=owned_by(os.getpid()))
    assert reaper.reap() == []
    assert docker.removed() == []


def test_a_server_older_than_the_limit_is_removed_even_if_its_owner_runs(docker: Docker) -> None:
    """A hung run (or a reused pid) keeps its owner alive; the age limit removes its servers all the same."""
    docker.add("karaoke-test-old", age=timedelta(hours=13), labels=owned_by(os.getpid()))
    docker.add("karaoke-test-young", age=timedelta(hours=11), labels=owned_by(os.getpid()))
    assert reaper.reap(timedelta(hours=12)) == ["karaoke-test-old"]
    assert docker.removed() == ["id-karaoke-test-old"]


def test_an_owner_in_another_pid_namespace_is_judged_by_age_only(docker: Docker) -> None:
    """A pid from another namespace (a container, a sandbox) says nothing here: it may be alive though not visible."""
    docker.add("karaoke-test-minio-1", labels=owned_by(dead_pid(), "pid:[1]"))
    docker.add("karaoke-test-minio-2", age=timedelta(days=2), labels=owned_by(dead_pid(), "pid:[1]"))
    assert reaper.reap() == ["karaoke-test-minio-2"]


def test_a_labelled_container_without_an_owner_is_judged_by_age_only(docker: Docker) -> None:
    """Older test servers, and the Caddy config tests' containers, carry only the karaoke-test label."""
    docker.add("caddyfile-test-new", labels={"karaoke-test": ""})
    docker.add("karaoke-test-redpanda-1795772505-2806090", age=timedelta(days=4), labels={"karaoke-test": ""})
    assert reaper.reap() == ["karaoke-test-redpanda-1795772505-2806090"]


@pytest.mark.parametrize("label_filter", ["honoured", "ignored"])
def test_a_container_without_the_label_is_never_touched(
    docker: Docker, monkeypatch: pytest.MonkeyPatch, label_filter: str
) -> None:
    """Not the game's compose stack, not anything else; even if docker's filter let one through, the label is checked."""
    if label_filter == "ignored":
        monkeypatch.setenv("DOCKER_IGNORES_FILTERS", "1")
    compose = {"com.docker.compose.project": "karaoke-game"}
    docker.add("karaoke-game-minio-1", age=timedelta(days=30), labels=compose)
    docker.add("karaoke-test-lookalike", age=timedelta(days=30), labels=None)
    docker.add("karaoke-test-minio-1", age=timedelta(days=30), labels=owned_by(dead_pid()))
    assert reaper.reap() == ["karaoke-test-minio-1"]
    assert docker.removed() == ["id-karaoke-test-minio-1"]


def test_only_labelled_containers_are_listed_and_no_volume_is_removed_by_itself(docker: Docker) -> None:
    """Volumes go only with their container (rm -v removes anonymous ones, never named ones): no docker volume call."""
    docker.add("karaoke-test-minio-1", labels=owned_by(dead_pid()))
    reaper.reap()
    listings = [call for call in docker.calls() if call[0] == "ps"]
    assert listings == [["ps", "-a", "-q", "--filter", "label=karaoke-test"]]
    assert not [call for call in docker.calls() if call[0] == "volume"]


def test_nothing_to_reap_removes_nothing(docker: Docker) -> None:
    docker.add("karaoke-test-minio-1", labels=owned_by(os.getpid()))
    reaper.reap()
    assert [call[0] for call in docker.calls()] == ["ps", "inspect"]


def test_no_test_containers_skips_the_inspect(docker: Docker) -> None:
    assert reaper.reap() == []
    assert [call[0] for call in docker.calls()] == ["ps"]


def test_without_docker_there_is_nothing_to_do(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert reaper.reap() == []


@pytest.mark.usefixtures("docker")
def test_with_docker_not_running_there_is_nothing_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_DOWN", "1")
    assert reaper.reap() == []


def test_the_command_line_reports_what_it_removed_and_takes_the_age_limit(
    docker: Docker, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.add("karaoke-test-minio-1", age=timedelta(hours=3), labels=owned_by(os.getpid()))
    assert reaper.main(["--max-age-hours", "2"]) == 0
    assert capsys.readouterr().out == "reaped karaoke-test-minio-1\n"
