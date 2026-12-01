"""Running git on a temp repo from inside a git hook."""

import os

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
