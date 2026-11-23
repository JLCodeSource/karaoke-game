"""commit-msg hook: Conventional Commits rules from CLAUDE.md."""


def check(message: str) -> list[str]:
    """Return what is wrong with a commit message (empty when it is fine)."""
    problems: list[str] = []
    del message  # stub: accepts everything
    return problems
