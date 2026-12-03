"""Starting a test container: a failed first ``docker run`` is retried once under a fresh name, docker's own error text
is reported, and no container is left in the Created state (``docker run -d --rm`` leaves one behind when the start
fails, for example on a port that is taken).

docker is replaced by a script of replies, because a real failed start cannot be made on demand.
"""

import os
import subprocess
from typing import Protocol

import pytest

from shared.testing import servers

BIND_ERROR = "docker: Error response from daemon: driver failed programming external connectivity: port is already allocated"


class FakeDocker:
    """Stands in for ``servers._docker``: ``run`` replies come from ``run_results`` in order, the rest succeed."""

    def __init__(self, *run_results: int) -> None:
        self.run_results = list(run_results)
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        if args[0] == "run":
            code = self.run_results.pop(0)
            stderr = BIND_ERROR if code else ""
            if code and check:
                raise subprocess.CalledProcessError(code, ["docker", *args], "", stderr)
            return subprocess.CompletedProcess(args, code, "", stderr)
        return subprocess.CompletedProcess(args, 0, "", "")

    def names(self, verb: str) -> list[str]:
        """The container name each ``verb`` call used (``--name`` for run, the last argument for rm)."""
        if verb == "run":
            return [call[call.index("--name") + 1] for call in self.calls if call[0] == "run"]
        return [call[-1] for call in self.calls if call[0] == verb]

    def run_options(self, option: str) -> list[str]:
        """The values the single ``run`` call gave ``option`` (``--label``, ``--tmpfs``), in order."""
        (run,) = [call for call in self.calls if call[0] == "run"]
        return [run[i + 1] for i, arg in enumerate(run) if arg == option]


class InstallDocker(Protocol):
    def __call__(self, *run_results: int) -> FakeDocker: ...


@pytest.fixture
def fake_docker(monkeypatch: pytest.MonkeyPatch) -> InstallDocker:
    """Installs a FakeDocker with the given ``run`` exit codes in place of ``servers._docker``."""

    def install(*run_results: int) -> FakeDocker:
        fake = FakeDocker(*run_results)
        monkeypatch.setattr(servers, "_docker", fake)
        return fake

    return install


@pytest.fixture
def docker(fake_docker: InstallDocker) -> FakeDocker:
    """A first start that fails (as on a taken port) and a retry that works."""
    return fake_docker(125, 0)


def test_a_failed_first_start_is_retried_once_under_a_fresh_name(docker: FakeDocker) -> None:
    with servers.container("postgres", ["image"], lambda: True):
        pass
    first, second = docker.names("run")
    assert first != second
    assert second.startswith("karaoke-test-postgres-")


def test_the_container_left_by_a_failed_start_is_removed(docker: FakeDocker) -> None:
    with servers.container("postgres", ["image"], lambda: True):
        pass
    first, second = docker.names("run")
    removed = docker.names("rm")
    assert first in removed  # the Created-state leftover
    assert second in removed  # and the one that ran, when the block ends


def test_two_failed_starts_fail_with_dockers_error_text_and_leave_nothing(fake_docker: InstallDocker) -> None:
    fake = fake_docker(125, 125)
    with (
        pytest.raises(pytest.fail.Exception, match="port is already allocated"),
        servers.container("postgres", ["image"], lambda: True),
    ):
        pytest.fail("the block must not run")
    assert len(fake.names("run")) == 2  # one retry, no more
    assert set(fake.names("run")) <= set(fake.names("rm"))


def test_a_start_that_works_first_time_is_not_retried(fake_docker: InstallDocker) -> None:
    fake = fake_docker(0)
    with servers.container("postgres", ["image"], lambda: True):
        pass
    assert len(fake.names("run")) == 1


def test_a_retry_builds_the_container_again_on_a_fresh_port(docker: FakeDocker, monkeypatch: pytest.MonkeyPatch) -> None:
    offered = iter([5001, 5002])
    monkeypatch.setattr(servers, "free_port", lambda: next(offered))
    ports: list[int] = []

    def build(port: int) -> servers.Spec[str]:
        ports.append(port)
        return servers.Spec(["-p", f"127.0.0.1:{port}:5432", "image"], lambda: True, f"url-on-{port}")

    with servers.served("postgres", build) as url:
        pass
    assert ports == [5001, 5002]
    assert url == "url-on-5002"  # what the test gets belongs to the attempt that ran
    assert docker.calls[-1][0] == "rm"


def test_a_specs_data_folders_are_tmpfs_so_no_volume_is_made(fake_docker: InstallDocker) -> None:
    """An image's VOLUME folder gets an anonymous volume unless something is mounted there; a tmpfs keeps the test data
    in memory and off the disk, and goes with the container."""
    fake = fake_docker(0)
    with servers.served("minio", lambda _port: servers.Spec(["image", "server", "/data"], lambda: True, None, ("/data",))):
        pass
    tmpfs = fake.run_options("--tmpfs")
    assert [mount.split(":")[0] for mount in tmpfs] == ["/data"]
    assert "mode=1777" in tmpfs[0]  # writable by an image that runs as its own user (Redpanda)
    (run,) = [call for call in fake.calls if call[0] == "run"]
    assert run.index("--tmpfs") < run.index("image")  # an option of docker's, not an argument of the image


def test_every_removal_also_removes_the_containers_volumes(docker: FakeDocker) -> None:
    """docker rm -f without -v leaves a container's anonymous volumes behind, even with --rm (the explicit rm wins)."""
    with servers.container("postgres", ["image"], lambda: True):
        pass
    removals = [call for call in docker.calls if call[0] == "rm"]
    assert len(removals) == 2
    assert all("-v" in call for call in removals)


def test_a_test_server_is_labelled_with_the_process_that_owns_it(fake_docker: InstallDocker) -> None:
    """The reaper removes a test server whose owner has died (a killed run never reaches its teardown). A pid only means
    something inside its own pid namespace, so that is recorded too."""
    fake = fake_docker(0)
    with servers.container("postgres", ["image"], lambda: True):
        pass
    labels = fake.run_options("--label")
    assert f"karaoke-test.pid={os.getpid()}" in labels
    assert f"karaoke-test.pidns={os.readlink('/proc/self/ns/pid')}" in labels
    assert f"-{os.getpid()}-" in fake.names("run")[0]  # and in the name, for whoever reads `docker ps`


def test_every_test_session_starts_by_reaping_abandoned_servers(monkeypatch: pytest.MonkeyPatch) -> None:
    """A killed run's servers are removed by the next run, in whichever suite it starts (shared/testing/reaper.py)."""
    reaped: list[bool] = []

    def reap() -> list[str]:
        reaped.append(True)
        return []

    monkeypatch.setattr(servers, "reap", reap)
    servers.pytest_sessionstart()
    assert reaped == [True]
