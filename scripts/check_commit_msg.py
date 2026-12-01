"""commit-msg hook: Conventional Commits rules from AGENTS.md."""

import re
import sys
from pathlib import Path

TYPES = ("test", "feat", "fix", "refactor", "docs", "chore", "ci")
MAX_SUBJECT = 72

_SUBJECT = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([^()\s]+\))?!?: \S")
_VAGUE = re.compile(r"^(?:\w+(?:\([^()\s]+\))?!?: )?(?:wip\b|fix stuff$)", re.IGNORECASE)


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
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    subject = lines[0].rstrip() if lines else ""
    if subject.startswith("Merge "):
        return []
    problems = _subject_problems(subject)
    if empty:
        what = "an empty refactor: commit" if subject.startswith("refactor") else "an empty commit"
        problems.append(f"{what} (no file changes): a refactor fixes something real, never --allow-empty")
    return problems


def main(argv: list[str]) -> int:
    """Hook entry point: argv holds the path of the commit message file."""
    if len(argv) != 1:
        print("usage: check_commit_msg.py <commit-message-file>", file=sys.stderr)
        return 2
    problems = check(Path(argv[0]).read_text())
    for problem in problems:
        print(f"commit message rejected: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
