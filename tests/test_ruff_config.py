"""The ruff-check pre-commit hook and a bare `ruff check` must agree (they once disagreed on the target Python)."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def hook_ruff_args() -> tuple[str, list[str]]:
    """The pinned ruff version and the args the ruff-check hook passes, minus --fix."""
    text = (ROOT / ".pre-commit-config.yaml").read_text()
    version = re.search(r"ruff-pre-commit.*?\n\s+rev: v([\d.]+)", text, re.DOTALL)
    args = re.search(r"id: ruff-check\s+args: \[([^\]]*)\]", text)
    assert version
    assert args
    return version.group(1), [a.strip() for a in args.group(1).split(",") if a.strip() and a.strip() != "--fix"]


def ruff_check(version: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["uvx", f"ruff@{version}", "check", "--no-cache", "--output-format=concise", *args, "."],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def ruff_check_path(version: str, path: str, *args: str) -> subprocess.CompletedProcess[str]:
    """The hook's run, from the repo root, limited to one path."""
    return subprocess.run(  # noqa: S603
        ["uvx", f"ruff@{version}", "check", "--no-cache", "--output-format=concise", *args, path],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_ruff_check_hook_passes() -> None:
    """Run ruff exactly as the hook does: it must not flag code the project's Python supports."""
    version, args = hook_ruff_args()
    result = ruff_check(version, *args)
    assert result.returncode == 0, result.stdout + result.stderr


def test_hook_and_bare_ruff_agree() -> None:
    """`--config ruff.toml` must change nothing about which Python ruff targets."""
    version, args = hook_ruff_args()
    assert ruff_check(version, *args).stdout == ruff_check(version).stdout


SERVICES = ["notes_service", "separation_service"]


def ruff_in_service(version: str, service: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run ruff bare inside a service folder, as a developer there would."""
    return subprocess.run(  # noqa: S603
        ["uvx", f"ruff@{version}", "check", "--no-cache", *args, "."],  # noqa: S607
        cwd=ROOT / service,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("service", SERVICES)
def test_bare_ruff_in_service_targets_py311(service: str) -> None:
    """The services run on Python 3.11, so a bare run inside one must target it."""
    version, _ = hook_ruff_args()
    result = ruff_in_service(version, service, "--show-settings")
    assert "linter.unresolved_target_version = 3.11" in result.stdout, result.stdout[:500] + result.stderr


@pytest.mark.parametrize("service", SERVICES)
def test_bare_ruff_in_service_agrees_with_hook(service: str) -> None:
    """For the service's files, a bare run inside it must report what the hook reports from the root."""
    version, args = hook_ruff_args()
    hook = ruff_check_path(version, service, *args)
    bare = ruff_in_service(version, service, "--output-format=concise")
    assert bare.stdout == hook.stdout.replace(f"{service}/", "")
    assert bare.returncode == hook.returncode
