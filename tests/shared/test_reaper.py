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
from tests.script_support import fake_on_path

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
        self.log = folder / "docker.log"
        self.state = folder / "containers.json"
        self.containers: list[dict[str, object]] = []
        monkeypatch.setenv("PATH", fake_on_path(folder, "docker", FAKE_DOCKER))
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
    docker: Docker, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(reaper, "temp_parents", lambda: [tmp_path])  # not the machine's leftovers
    docker.add("karaoke-test-minio-1", age=timedelta(hours=3), labels=owned_by(os.getpid()))
    assert reaper.main(["--max-age-hours", "2"]) == 0
    assert capsys.readouterr().out == "reaped karaoke-test-minio-1\n"


# The npm homes scripts/test-changed-lib.sh's node_docker makes: karaoke-npm-home.<pid>.<pid namespace inode>.<random>,
# removed when the container ends. A killed run leaves its home behind, in TMPDIR or /tmp.


def own_namespace() -> str:
    return "".join(c for c in os.readlink("/proc/self/ns/pid") if c.isdigit())


def npm_home(folder: Path, pid: int, namespace: str | None = None, *, age: timedelta = timedelta(minutes=5)) -> Path:
    home = folder / f"karaoke-npm-home.{pid}.{namespace or own_namespace()}.Ab12Cd"
    (home / ".npm" / "_cacache").mkdir(parents=True)
    (home / ".npm" / "_cacache" / "entry").write_text("cached")
    then = (datetime.now(UTC) - age).timestamp()
    os.utime(home, (then, then))
    return home


def test_an_npm_home_whose_run_died_is_removed(tmp_path: Path) -> None:
    home = npm_home(tmp_path, dead_pid())
    assert reaper.reap_temp_folders(folders=[tmp_path]) == [str(home)]
    assert not home.exists()


def test_an_npm_home_whose_run_is_running_is_kept(tmp_path: Path) -> None:
    home = npm_home(tmp_path, os.getpid())
    assert reaper.reap_temp_folders(folders=[tmp_path]) == []
    assert home.exists()


@pytest.mark.parametrize("prefix", ["karaoke-run", "karaoke-npm-home"])
def test_a_live_runs_folder_is_never_reaped_however_old(tmp_path: Path, prefix: str) -> None:
    """A run can wait hours for a slot, and nothing touches its folder meanwhile: age says nothing about a live owner."""
    folder = tmp_path / f"{prefix}.{os.getpid()}.{own_namespace()}.Ab12Cd"
    folder.mkdir()
    then = (datetime.now(UTC) - timedelta(days=30)).timestamp()
    os.utime(folder, (then, then))
    assert reaper.reap_temp_folders(timedelta(hours=1), folders=[tmp_path]) == []
    assert folder.exists()


def test_an_npm_home_from_another_pid_namespace_is_judged_by_age_only(tmp_path: Path) -> None:
    """A run in a sandbox or a container has pids this process cannot see."""
    young = npm_home(tmp_path, dead_pid(), "1")
    old = npm_home(tmp_path / "old", dead_pid(), "1", age=timedelta(days=2))
    assert reaper.reap_temp_folders(folders=[tmp_path, tmp_path / "old"]) == [str(old)]
    assert young.exists()


def test_an_npm_home_without_an_owner_in_its_name_is_judged_by_age_only(tmp_path: Path) -> None:
    """Homes made before the name carried the owner: karaoke-npm-home.<random>."""
    young, old = tmp_path / "karaoke-npm-home.Ab12Cd", tmp_path / "karaoke-npm-home.Ef34Gh"
    young.mkdir()
    old.mkdir()
    then = (datetime.now(UTC) - timedelta(days=2)).timestamp()
    os.utime(old, (then, then))
    assert reaper.reap_temp_folders(folders=[tmp_path]) == [str(old)]


def test_nothing_but_an_abandoned_npm_home_is_touched(tmp_path: Path) -> None:
    then = (datetime.now(UTC) - timedelta(days=30)).timestamp()
    for name in ("karaoke-test-data", "npm-home.1.2.x", "other"):
        (tmp_path / name).mkdir()
        os.utime(tmp_path / name, (then, then))
    (tmp_path / f"karaoke-npm-home.{dead_pid()}.{own_namespace()}.file").write_text("not a folder")
    assert reaper.reap_temp_folders(folders=[tmp_path]) == []
    assert len(list(tmp_path.iterdir())) == 4


def test_an_npm_home_that_cannot_be_removed_is_skipped_and_the_rest_still_go(tmp_path: Path) -> None:
    stuck = npm_home(tmp_path / "stuck", dead_pid())
    gone = npm_home(tmp_path, dead_pid())
    (stuck / ".npm").chmod(0o500)  # its contents cannot be deleted
    try:
        assert reaper.reap_temp_folders(folders=[tmp_path / "stuck", tmp_path]) == [str(gone)]
    finally:
        (stuck / ".npm").chmod(0o700)


def test_a_missing_folder_is_skipped(tmp_path: Path) -> None:
    assert reaper.reap_temp_folders(folders=[tmp_path / "missing"]) == []


def test_the_command_line_also_removes_abandoned_npm_homes(
    docker: Docker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    del docker  # no containers
    homes = tmp_path / "tmp"
    home = npm_home(homes, dead_pid())
    monkeypatch.setattr(reaper, "temp_parents", lambda: [homes])
    assert reaper.main([]) == 0
    assert capsys.readouterr().out == f"reaped {home}\n"


def test_npm_homes_are_looked_for_in_tmpdir_and_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """test-changed.sh may run with TMPDIR on a disk; homes from before that, or from runs without it, are in /tmp."""
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr("tempfile.tempdir", None)  # gettempdir() caches its answer
    assert reaper.temp_parents() == [tmp_path, Path("/tmp")]  # noqa: S108 - the folder looked in, not written to


def test_the_temporary_folder_of_a_run_that_died_is_removed(tmp_path: Path) -> None:
    """scripts/test-changed.sh names each run's folder karaoke-run.<pid>.<pid namespace inode>.<random>."""
    gone = subprocess.Popen(["true"])  # noqa: S607
    gone.wait()
    namespace = "".join(c for c in os.readlink("/proc/self/ns/pid") if c.isdigit())
    dead = tmp_path / f"karaoke-run.{gone.pid}.{namespace}.abc123"
    alive = tmp_path / f"karaoke-run.{os.getpid()}.{namespace}.abc123"
    for folder in (dead, alive):
        folder.mkdir()
    assert reaper.reap_temp_folders(folders=[tmp_path]) == [str(dead)]
    assert alive.exists()
