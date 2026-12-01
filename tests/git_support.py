"""Running git on a temp repo from inside a git hook."""

import os
import subprocess
from pathlib import Path

# What git exports to a hook (GIT_DIR, ...) names the repo being pushed; a git call aimed at a temp repo that inherits it
# works on that repo instead (`git init` re-initialises it and, with no work tree, sets core.bare=true).
GIT_ENV_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def without_git_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """ENV (default: this process's environment) without the variables that point git at a particular repo."""
    return {k: v for k, v in (os.environ if env is None else env).items() if k not in GIT_ENV_VARS}


def git(repo: Path, *args: str) -> str:
    """Run `git -C REPO ARGS` with the hook's repo variables removed, and return its stdout without the trailing newline."""
    done = subprocess.run(  # noqa: S603 -- arguments from the tests
        ["git", "-C", str(repo), *args],  # noqa: S607 -- git from PATH, arguments from the tests
        env=without_git_env(),
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.rstrip("\n")


def init_repo(path: Path) -> Path:
    """A fresh repo at PATH on branch `main`, with an identity, no signing and no hooks of its own."""
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    for key, value in (
        ("user.name", "Tester"),
        ("user.email", "tester@example.invalid"),
        ("commit.gpgsign", "false"),
        ("core.hooksPath", "/dev/null"),
    ):
        git(path, "config", key, value)
    return path


def write_files(repo: Path, files: dict[str, str]) -> None:
    """Write FILES (path relative to REPO -> content) and stage them."""
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    git(repo, "add", "-A")


def commit(repo: Path, message: str, files: dict[str, str] | None = None) -> str:
    """Commit FILES (when given; an empty commit when not) with MESSAGE and return the new commit's hash."""
    write_files(repo, files or {})
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")
