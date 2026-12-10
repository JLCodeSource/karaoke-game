"""Two e2e stacks up at once on one machine: each run's project, ports, folders and network are its own, so full checks run
side by side. Only the broker and the store start (no image is built), which is where fixed ports and names would clash."""

import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.compose_support import ROOT, stack_environment
from tests.git_support import without_git_env

# MinIO refuses a root user under 3 characters or a password under 8
LOGIN = {"MINIO_ROOT_USER": "e2e", "MINIO_ROOT_PASSWORD": "e2e-password-not-a-secret"}

# One run's stack, as scripts/test-changed.sh brings it up: it says when it is healthy, then holds until `release` exists
STACK = """
set -euo pipefail
source scripts/test-changed-lib.sh
e2e_ports
tls=$1/tls
mkdir "$tls"
ops/redpanda-tls.sh "$tls" >/dev/null
export REDPANDA_TLS_DIR=$tls
project=$(run_name)
compose=(docker compose -p "$project" -f docker-compose.yml -f docker-compose.e2e.yml)
down() { "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1; stack_leftovers "$project"; }
trap down EXIT
"${compose[@]}" up -d redpanda minio >/dev/null 2>&1
for _ in $(seq 1 120); do
  if "${compose[@]}" exec -T redpanda rpk cluster health -X admin.tls.enabled=true -X admin.tls.ca=/tls/ca.pem 2>/dev/null |
    grep -q 'Healthy:.*true' && curl -sf "http://$E2E_MINIO_ENDPOINT/minio/health/live"; then
    echo "$project $HOST_PORT_KAFKA $HOST_PORT_MINIO" >"$1/ready"
    break
  fi
  sleep 1
done
[ -f "$1/ready" ]
for _ in $(seq 1 300); do [ -f "$1/release" ] && break; sleep 1; done
"""


@pytest.fixture
def two_stacks(tmp_path: Path) -> Iterator[list[Path]]:
    """Two stacks started at the same moment; yields their folders and takes both down afterwards."""
    if subprocess.run(["docker", "info"], capture_output=True, check=False).returncode != 0:  # noqa: S607
        pytest.skip("docker is not available")
    folders = [tmp_path / name for name in ("first", "second")]
    runs = []
    for folder in folders:
        folder.mkdir()
        environment = without_git_env(stack_environment(**LOGIN))
        with (folder / "log").open("w") as log:
            runs.append(
                subprocess.Popen(  # noqa: S603 -- our own script
                    ["bash", "-c", STACK, "stack", str(folder)],  # noqa: S607
                    cwd=ROOT,
                    env=environment,
                    stdout=log,
                    stderr=log,
                )
            )
    try:
        deadline = time.monotonic() + 180
        while not all((folder / "ready").exists() for folder in folders):
            failed = [folder for folder, run in zip(folders, runs, strict=True) if run.poll() is not None]
            assert not failed, (failed[0] / "log").read_text()
            assert time.monotonic() < deadline, "the stacks never became healthy"
            time.sleep(0.5)
        yield folders
    finally:
        for folder in folders:
            (folder / "release").touch()
        codes = [run.wait(timeout=120) for run in runs]
    assert codes == [0, 0], [(folder / "log").read_text() for folder in folders]


def test_two_stacks_run_side_by_side_on_their_own_projects_and_ports(two_stacks: list[Path]) -> None:
    first, second = ((folder / "ready").read_text().split() for folder in two_stacks)
    assert first[0] != second[0]
    assert not set(first[1:]) & set(second[1:])
