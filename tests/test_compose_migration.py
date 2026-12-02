"""ops/migrate-data-ownership.sh hands MinIO's, Caddy's and the backups' folders to the unprivileged user, once, as root."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.compose_support import ROOT

SCRIPT = ROOT / "ops" / "migrate-data-ownership.sh"


class Machine:
    """A directory of shims standing in for `id` (who is running) and `chown` (what the script asked for)."""

    def __init__(self, tmp_path: Path, *, uid: int = 0) -> None:
        self.tmp_path = tmp_path
        self.log = tmp_path / "chown.log"
        self.env_file = tmp_path / "env"
        self.data = tmp_path / "data"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "id").write_text(f"#!/bin/sh\necho {uid}\n")
        (bin_dir / "chown").write_text(f'#!/bin/sh\necho "$@" >> "{self.log}"\n')
        for shim in bin_dir.iterdir():
            shim.chmod(0o755)
        self.bin = bin_dir

    def run(self, env_text: str = "", *args: str) -> subprocess.CompletedProcess[str]:
        self.env_file.write_text(env_text)
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.tmp_path)}
        return subprocess.run(  # noqa: S603
            [str(SCRIPT), "--env-file", str(self.env_file), *args],
            capture_output=True, text=True, check=False, env=env, cwd=self.tmp_path,
        )  # fmt: skip

    def chowned(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def test_it_hands_the_three_folders_to_the_default_user(machine: Machine) -> None:
    result = machine.run(f"KARAOKE_DATA_DIR={machine.data}\n")
    assert result.returncode == 0, result.stderr
    assert machine.chowned() == [f"-R -h 10001:10001 {machine.data / name}" for name in ("minio", "caddy", "backups")]


def test_the_folders_and_the_user_come_from_the_env_file(machine: Machine) -> None:
    songs, certs, dumps = (machine.tmp_path / name for name in ("songs", "certs", "dumps"))
    result = machine.run(
        f"KARAOKE_DATA_DIR={machine.data}\nMINIO_DATA_DIR={songs}\nCADDY_DATA_DIR={certs}\n"
        f"BACKUP_DATA_DIR={dumps}\nDATA_UID=1234\nDATA_GID=4321\n"
    )
    assert result.returncode == 0, result.stderr
    assert machine.chowned() == [f"-R -h 1234:4321 {path}" for path in (songs, certs, dumps)]


def test_it_creates_a_folder_that_is_missing_so_docker_does_not_create_it_as_root(machine: Machine) -> None:
    machine.run(f"KARAOKE_DATA_DIR={machine.data}\n")
    assert (machine.data / "minio").is_dir()


def test_it_leaves_postgres_and_the_music_alone(machine: Machine) -> None:
    postgres, music = machine.tmp_path / "pg", machine.tmp_path / "music"
    machine.run(f"KARAOKE_DATA_DIR={machine.data}\nPOSTGRES_DATA_DIR={postgres}\nMUSIC_DIR={music}\n")
    assert machine.chowned()  # it did run
    assert not any(str(postgres) in line or str(music) in line for line in machine.chowned())
    assert not postgres.exists()
    assert not music.exists()


def test_a_dry_run_changes_nothing_and_says_what_it_would_do(machine: Machine) -> None:
    result = machine.run(f"KARAOKE_DATA_DIR={machine.data}\n", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert machine.chowned() == []
    assert not machine.data.exists()
    assert f"would chown -R -h 10001:10001 {machine.data / 'minio'}" in result.stdout


def test_it_refuses_to_run_unless_root_and_says_how(tmp_path: Path) -> None:
    machine = Machine(tmp_path, uid=1000)
    result = machine.run(f"KARAOKE_DATA_DIR={machine.data}\n")
    assert result.returncode != 0
    assert "sudo" in result.stderr
    assert machine.chowned() == []
    assert not machine.data.exists()


def test_it_is_executable_and_runs_on_a_plain_posix_shell() -> None:
    assert os.access(SCRIPT, os.X_OK)
    assert SCRIPT.read_text().splitlines()[0] == "#!/bin/sh"


def test_nothing_runs_it_automatically() -> None:
    """Only the user runs it, once, as root: no compose file, script, Makefile or workflow may call it (a comment may
    name it)."""
    callers = [
        path.relative_to(ROOT).as_posix()
        for pattern in ("docker-compose*.yml", "Makefile", "scripts/*", ".github/workflows/*", "*/Dockerfile")
        for path in ROOT.glob(pattern)
        if path.is_file()
        and any(
            "migrate-data-ownership" in line and not line.lstrip().startswith("#") for line in path.read_text().splitlines()
        )
    ]
    assert callers == []
