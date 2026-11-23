"""commit-msg hook: Conventional Commits rules from CLAUDE.md."""

import re
import sys
from pathlib import Path

TYPES = ("test", "feat", "fix", "refactor", "docs", "chore", "ci")
MAX_SUBJECT = 72

_SUBJECT = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([^()\s]+\))?!?: (?P<text>\S.*)$")
_VAGUE = re.compile(r"\bwip\b|^fix stuff$", re.IGNORECASE)


def check(message: str) -> list[str]:
    """Return what is wrong with a commit message (empty when it is fine)."""
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    subject = lines[0].rstrip() if lines else ""
    if subject.startswith("Merge "):
        return []
    problems: list[str] = []
    match = _SUBJECT.match(subject)
    if match is None:
        problems.append(f"subject must be '<type>[(scope)]: <what>' with type one of {', '.join(TYPES)}")
    elif _VAGUE.search(match.group("text")):
        problems.append("subject is vague (WIP, fix stuff): say what changed")
    elif _VAGUE.search(subject):
        problems.append("subject is vague")
    if len(subject) > MAX_SUBJECT:
        problems.append(f"subject is {len(subject)} characters; at most {MAX_SUBJECT}")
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
