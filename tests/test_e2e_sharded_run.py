"""scripts/test-changed.sh runs the browser specs in shards, each against a compose stack of its own, and takes every stack
down. The real script on a throwaway history, with docker, uv and the rest stubbed."""

import subprocess
from pathlib import Path

import pytest

from tests.script_support import SCRIPTS, script_function
from tests.test_test_changed_lib import (
    branch_changing_all,
    clean_env,
    logged_calls,
    logging_stubs,
    machine,
    path_with,
    repo,
    stub_tool,
)

__all__ = ["repo"]  # the fixture: a clone whose origin has main and dev

SPECS = ["e2e/specs/one.spec.mjs", "e2e/specs/two.spec.mjs", "e2e/specs/three.spec.mjs"]
Run = tuple[subprocess.CompletedProcess[str], list[str]]


def isolated_env(tmp_path: Path, bin_dir: Path) -> dict[str, str]:
    """The environment of a run that reads nothing of the machine it is on: a quiet machine's load and memory, three slots,
    and folders of its own."""
    scratch = tmp_path / "scratch"  # the run's folders: no other run's reaper or clean-up shares it
    scratch.mkdir()
    return clean_env(
        PATH=path_with(bin_dir),
        KARAOKE_E2E_SHARDS="3",
        KARAOKE_TEST_SLOTS="3",
        KARAOKE_SETTLE_SECONDS="0",
        KARAOKE_FULLCHECK_LOCK=str(tmp_path / "lock"),
        TMPDIR=str(scratch),
        **machine(tmp_path),  # the load and memory of a quiet machine, not of whichever one runs the tests
        TEST_MINIO_ENDPOINT="x:1",
        TEST_REDPANDA_BROKERS="x:2",
    )


def stubbed_tools(tmp_path: Path, failing_spec: str) -> tuple[Path, Path]:
    """The folder of stub tools the run finds first, and the log of their calls; FAILING_SPEC's browser tests fail."""
    bin_dir, log = logging_stubs(tmp_path, ("uv", "uvx", "curl"))
    fails = f'case "$*" in *"playwright test"*"{failing_spec}"*) exit 1 ;; esac\n' if failing_spec else ""
    stub_tool(
        bin_dir, "docker", f'echo "docker $*" >> "{log}"\n{fails}case "$*" in *"cluster health"*) echo "Healthy: true" ;; esac'
    )
    lines = "".join(f"echo {spec}; " for spec in SPECS)
    ports = "*shared.testing.ports*) seq 40001 40012 ;;"
    host = '*e2e_host*) echo "export E2E_HOST_NAME=host" ;;'
    stub_tool(bin_dir, "python3", f'case "$*" in *e2e_shards*) {lines};; {ports} {host} esac')
    # The player runs on the host's Node when it is 24 or newer, as on GitHub's runners, and in docker otherwise: say it is
    # old, so that it always runs in the stubbed docker, wherever the tests run.
    stub_tool(bin_dir, "node", "echo 0")
    return bin_dir, log


def sharded_run(repo: Path, tmp_path: Path, failing_spec: str = "") -> Run:
    """A run of a container change with three shards; FAILING_SPEC's browser tests fail."""
    areas = ("karaoke_app", "separation_service", "notes_service", "mcp_service", "frontend")
    branch_changing_all(repo, "docker-compose.yml", *(f"{area}/x.py" for area in areas))  # every suite runs
    (repo / "ops").mkdir()
    (repo / "ops" / "redpanda-tls.sh").write_text("#!/bin/sh\n")
    (repo / "ops" / "redpanda-tls.sh").chmod(0o755)
    bin_dir, log = stubbed_tools(tmp_path, failing_spec)
    env = isolated_env(tmp_path, bin_dir)
    command = ["bash", "scripts/test-changed.sh"]
    result = subprocess.run(  # noqa: S603 -- the script under test
        command, cwd=repo, capture_output=True, text=True, env=env, timeout=120
    )
    return result, logged_calls(log)


def projects(calls: list[str], command: str) -> set[str]:
    """The compose projects `docker compose ... COMMAND` ran for."""
    return {call.split()[3] for call in calls if call.startswith("docker compose -p ") and f" {command}" in call}


def browser_runs(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("docker run") and "playwright test -c" in call]


def shard_runs(calls: list[str]) -> list[str]:
    """The browser runs of the shards themselves, without the sign-up approval run that follows the first."""
    return [run for run in browser_runs(calls) if "approval" not in run]


def test_each_shard_runs_its_own_specs_against_its_own_stack(repo: Path, tmp_path: Path) -> None:
    result, calls = sharded_run(repo, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    stacks = projects(calls, "up -d")
    assert len(stacks) == 3, (stacks, calls)
    runs = shard_runs(calls)
    assert sorted(spec for run in runs for spec in SPECS if spec in run) == sorted(SPECS)
    assert len({run.split("--network ")[1].split()[0] for run in runs}) == 3, runs  # each in its own stack's network


def test_the_browser_tools_are_installed_once_before_the_shards(repo: Path, tmp_path: Path) -> None:
    _, calls = sharded_run(repo, tmp_path)
    installs = [call for call in calls if call.startswith("docker run") and "@playwright/test@" in call]
    assert len(installs) == 1, (installs, calls)
    assert "playwright test -c" not in installs[0]


def test_every_shards_stack_is_taken_down(repo: Path, tmp_path: Path) -> None:
    _, calls = sharded_run(repo, tmp_path)
    assert projects(calls, "down -v") == projects(calls, "up -d") != set()


@pytest.mark.parametrize("spec", [SPECS[0], SPECS[1]], ids=["the first shard", "another shard"])
def test_a_failing_shard_fails_the_run_and_the_stacks_still_go_down(repo: Path, tmp_path: Path, spec: str) -> None:
    result, calls = sharded_run(repo, tmp_path, failing_spec=spec)
    assert result.returncode != 0
    assert len(shard_runs(calls)) == 3, "the other shards finish"
    assert len(projects(calls, "down -v")) == 3, calls


def test_the_shards_are_admitted_once_the_first_stack_is_up_and_only_for_the_e2e_section() -> None:
    """The load of that moment decides, and the extra slots are free again when the browser tests end."""
    step = script_function("e2e_section")
    assert step.index('e2e_stack_up "$project"') < step.index("take_shard_slots") < step.index("scripts/e2e_shards.py")
    assert "take_shard_slots" not in (SCRIPTS / "test-changed.sh").read_text().replace(step, "")
