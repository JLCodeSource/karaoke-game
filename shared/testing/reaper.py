"""Removes the test servers a run left behind, with their volumes.

    python3 -m shared.testing.reaper [--max-age-hours N]

A run that is killed before its teardown (OOM kill, kill -9, a closed session) leaves its servers running. Every test server
carries the ``karaoke-test`` label, and the ones started by shared/testing/servers.py and scripts/test-changed.sh name their
owner: ``karaoke-test.pid`` and ``karaoke-test.pidns`` (the process and its pid namespace). A container is removed when

- its owner is dead, judged only when the owner's pid namespace is this process's own (elsewhere the pid means nothing), or
- it is older than the age limit (12 hours by default), whatever its owner: a hung run, a reused pid, no owner labels.

It also removes what a killed run of scripts/test-changed.sh leaves: its own TMPDIR
(``karaoke-run.<pid>.<pid namespace inode>.<random>``) and the npm homes of node_docker
(``karaoke-npm-home.<pid>.<pid namespace inode>.<random>`` in TMPDIR or /tmp). A folder whose owner can be judged goes only
once that owner is dead, however old it is (a run may wait hours for a slot without writing to it); age decides only for the
rest. A reused pid merely keeps a dead run's folder until that process ends.

Only containers with the ``karaoke-test`` label are ever touched, so the game's compose stack is safe. They are removed with
``docker rm -f -v``, which takes their anonymous volumes; no volume is removed by itself, so named volumes are safe too.

scripts/test-changed.sh runs it first, servers.py at the start of every pytest session, and the weekly user timer in
ops/systemd/ runs it on its own. Standard library only: the system python3 runs it.
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

LABEL = "karaoke-test"
OWNER_PID = f"{LABEL}.pid"
OWNER_PIDNS = f"{LABEL}.pidns"
MAX_AGE = timedelta(hours=12)
NPM_HOME = "karaoke-npm-home"
RUN_FOLDER = "karaoke-run"  # one per run of scripts/test-changed.sh, its TMPDIR; named as an npm home is


def owner_labels() -> dict[str, str]:
    """This process and its pid namespace, as the owner labels of a test server it starts."""
    return {OWNER_PID: str(os.getpid()), OWNER_PIDNS: pid_namespace()}


def pid_namespace() -> str:
    return os.readlink("/proc/self/ns/pid")


def reap(max_age: timedelta = MAX_AGE) -> list[str]:
    """Remove the abandoned test servers; return their names. Without a running docker there is nothing to do."""
    docker = shutil.which("docker")
    if docker is None:
        return []
    listed = _run(docker, "ps", "-a", "-q", "--filter", f"label={LABEL}")
    ids = listed.stdout.split() if listed.returncode == 0 else []
    if not ids:
        return []
    # A container that --rm removed since the listing makes inspect fail, but the others are still printed
    containers = json.loads(_run(docker, "inspect", *ids).stdout or "[]")
    doomed = [container for container in containers if _abandoned(container, max_age)]
    if doomed:
        _run(docker, "rm", "-f", "-v", *(container["Id"] for container in doomed))
    return [container["Name"].lstrip("/") for container in doomed]


def temp_parents() -> list[Path]:
    """Where node_docker makes its npm homes: TMPDIR (mktemp -t), and /tmp for runs without it or from before it."""
    return list(dict.fromkeys([Path(tempfile.gettempdir()), Path("/tmp")]))  # noqa: S108 - looked in, not written to


def reap_temp_folders(max_age: timedelta = MAX_AGE, folders: list[Path] | None = None) -> list[str]:
    """Remove the abandoned run folders and npm homes in ``folders`` (default: temp_parents()); return their paths."""
    reaped = []
    for folder in temp_parents() if folders is None else folders:
        for temp in sorted(path for prefix in (NPM_HOME, RUN_FOLDER) for path in folder.glob(f"{prefix}.*")):
            if not temp.is_dir() or temp.is_symlink() or not _temp_folder_abandoned(temp, max_age):
                continue
            try:
                shutil.rmtree(temp)
            except OSError:  # another user's, or a file we may not delete: leave it to its owner
                continue
            reaped.append(str(temp))
    return reaped


def _temp_folder_abandoned(temp: Path, max_age: timedelta) -> bool:
    parts = temp.name.split(".")  # <name>.<pid>.<pid namespace inode>.<random>; older homes have no owner
    owner = (parts[1], parts[2]) if len(parts) == 4 else (None, None)
    if owner_known(*owner):
        return owner_dead(*owner)
    return too_old(datetime.fromtimestamp(temp.stat().st_mtime, UTC), max_age)


def _run(docker: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([docker, *args], capture_output=True, text=True, check=False)  # noqa: S603 - our own args


def _abandoned(container: dict[str, object], max_age: timedelta) -> bool:
    config = container["Config"]
    labels = (config.get("Labels") if isinstance(config, dict) else None) or {}
    if LABEL not in labels:
        return False
    created = datetime.fromisoformat(str(container["Created"]))
    return too_old(created, max_age) or owner_dead(labels.get(OWNER_PID), labels.get(OWNER_PIDNS))


def too_old(created: datetime, max_age: timedelta) -> bool:
    return datetime.now(UTC) - created > max_age


def owner_known(pid: str | None, pidns: str | None) -> bool:
    """Whether this process can tell if the owner lives: its pid and pid namespace are given, and the namespace is ours."""
    return bool(pid and pid.isdigit() and pidns) and _inode(str(pidns)) == _inode(pid_namespace())


def owner_dead(pid: str | None, pidns: str | None) -> bool:
    """Whether the owning process is gone. Judged only in this process's own pid namespace, which a label gives as
    ``pid:[<inode>]`` and an npm home's name as the bare inode; elsewhere a pid means nothing, so it counts as alive."""
    return owner_known(pid, pidns) and not _alive(int(str(pid)))


def _inode(pidns: str) -> str:
    return "".join(c for c in pidns if c.isdigit())


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # it exists, as another user's process
        return True
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Remove the test servers and npm homes whose run died or that are too old.")
    parser.add_argument("--max-age-hours", type=float, default=MAX_AGE.total_seconds() / 3600)
    options = parser.parse_args(argv)
    max_age = timedelta(hours=options.max_age_hours)
    for name in [*reap(max_age), *reap_temp_folders(max_age)]:
        print(f"reaped {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
