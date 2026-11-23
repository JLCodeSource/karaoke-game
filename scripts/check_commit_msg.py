"""commit-msg hook: Conventional Commits rules from CLAUDE.md."""

import re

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
    """Hook entry point; the stub does nothing yet."""
    del argv
    return 0
