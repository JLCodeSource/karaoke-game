"""Pre-push and CI check: the commits of a branch follow test -> feat/fix -> refactor (AGENTS.md)."""

from pathlib import Path


def check_history(rev_range: str, repo: Path) -> list[str]:
    """What is wrong with the commits in REV_RANGE of REPO, one line each (empty when the history is fine)."""
    del rev_range, repo  # stub: the next commit walks the history
    return []
