"""Starting a test container: a failed first ``docker run`` is retried once under a fresh name, docker's own error text
is reported, and no container is left in the Created state (``docker run -d --rm`` leaves one behind when the start
fails, for example on a port that is taken).

docker is replaced by a script of replies, because a real failed start cannot be made on demand.
"""

import subprocess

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
        if args[0] == "info":
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 0, "", "")

    def names(self, verb: str) -> list[str]:
        """The container name each ``verb`` call used (``--name`` for run, the last argument for rm)."""
        if verb == "run":
            return [call[call.index("--name") + 1] for call in self.calls if call[0] == "run"]
        return [call[-1] for call in self.calls if call[0] == verb]


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    fake = FakeDocker(125, 0)
    monkeypatch.setattr(servers, "_docker", fake)
    return fake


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


def test_two_failed_starts_fail_with_dockers_error_text_and_leave_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDocker(125, 125)
    monkeypatch.setattr(servers, "_docker", fake)
    with (
        pytest.raises(pytest.fail.Exception, match="port is already allocated"),
        servers.container("postgres", ["image"], lambda: True),
    ):
        pytest.fail("the block must not run")
    assert len(fake.names("run")) == 2  # one retry, no more
    assert set(fake.names("run")) <= set(fake.names("rm"))


def test_a_start_that_works_first_time_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDocker(0)
    monkeypatch.setattr(servers, "_docker", fake)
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
