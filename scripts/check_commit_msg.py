"""commit-msg hook: Conventional Commits rules from AGENTS.md."""

import os
import re
import subprocess
import sys
from pathlib import Path

TYPES = ("test", "feat", "fix", "refactor", "docs", "chore", "ci")
MAX_SUBJECT = 72

_SUBJECT = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([^()\s]+\))?!?: \S")
_VAGUE = re.compile(r"^(?:\w+(?:\([^()\s]+\))?!?: )?(?:wip\b|fix stuff$)", re.IGNORECASE)


def _subject(message: str) -> str:
    """The first line of MESSAGE that is not a comment."""
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    return lines[0].rstrip() if lines else ""


def _subject_problems(subject: str) -> list[str]:
    """What is wrong with a subject line on its own."""
    problems: list[str] = []
    if _SUBJECT.match(subject) is None:
        problems.append(f"subject must be '<type>[(scope)]: <what>' with type one of {', '.join(TYPES)}")
    if _VAGUE.search(subject):
        problems.append("subject is vague (WIP, fix stuff): say what changed")
    if len(subject) > MAX_SUBJECT:
        problems.append(f"subject is {len(subject)} characters; at most {MAX_SUBJECT}")
    return problems


def check(message: str, *, empty: bool = False) -> list[str]:
    """Return what is wrong with a commit message (empty when it is fine). EMPTY: the commit changes no file."""
    subject = _subject(message)
    if subject.startswith("Merge "):
        return []
    problems = _subject_problems(subject)
    if empty:
        what = "an empty refactor: commit" if subject.startswith("refactor") else "an empty commit"
        problems.append(f"{what} (no file changes): a refactor fixes something real, never --allow-empty")
    return problems


def _staged_diff_status(*options: str) -> int:
    """Exit status of `git diff --cached --quiet`: 0 nothing staged, 1 changes, anything else not a repo."""
    return subprocess.run(["git", "diff", "--cached", "--quiet", *options], check=False).returncode  # noqa: S603, S607 -- git from PATH


def _staged_state() -> tuple[bool, bool]:
    """(nothing is staged, only whitespace is) for the commit being made. An amend, or no repo, says (False, False)."""
    if "amend" in os.environ.get("GIT_REFLOG_ACTION", ""):
        return False, False
    changed = _staged_diff_status()
    if changed == 0:
        return True, False
    if changed != 1:
        return False, False
    return False, _staged_diff_status("-w") == 0


def main(argv: list[str]) -> int:
    """Hook entry point: argv holds the path of the commit message file."""
    if len(argv) != 1:
        print("usage: check_commit_msg.py <commit-message-file>", file=sys.stderr)
        return 2
    message = Path(argv[0]).read_text()
    empty, whitespace_only = _staged_state()
    problems = check(message, empty=empty)
    if whitespace_only and _subject(message).startswith("refactor"):
        print("commit message warning: this refactor: only changes whitespace; fix something real", file=sys.stderr)
    for problem in problems:
        print(f"commit message rejected: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
