"""The ruff-check pre-commit hook and a bare `ruff check` must agree (they once disagreed on the target Python)."""

import re
import subprocess
from pathlib import Path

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


def test_ruff_check_hook_passes() -> None:
    """Run ruff exactly as the hook does: it must not flag code the project's Python supports."""
    version, args = hook_ruff_args()
    result = ruff_check(version, *args)
    assert result.returncode == 0, result.stdout + result.stderr


def test_hook_and_bare_ruff_agree() -> None:
    """`--config ruff.toml` must change nothing about which Python ruff targets."""
    version, args = hook_ruff_args()
    assert ruff_check(version, *args).stdout == ruff_check(version).stdout
