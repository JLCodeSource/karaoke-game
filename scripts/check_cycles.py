"""Pre-push and CI check: the commits of a branch follow test -> feat/fix -> refactor (AGENTS.md)."""

import re
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

_TYPE = re.compile(r"^(\w+)(?:\([^()\s]+\))?!?:")
_FIELD, _END = "\x1f", "\x1e"


class Phase(Enum):
    """Where a branch stands in the cycle it is in."""

    NONE = "no cycle yet"
    RED = "test: seen"
    GREEN = "feat:/fix: seen"
    DONE = "refactor: seen"


@dataclass(frozen=True)
class Commit:
    """A commit that is not a merge."""

    sha: str
    subject: str

    @property
    def kind(self) -> str:
        """The Conventional Commits type of the subject ('' when it has none)."""
        found = _TYPE.match(self.subject)
        return found.group(1) if found else ""

    @property
    def label(self) -> str:
        """How a problem names the commit."""
        return f"{self.sha[:7]} {self.subject}"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)  # noqa: S603, S607 -- git from PATH
    return done.stdout


def _commits(rev_range: str, repo: Path) -> list[Commit]:
    """The commits of REV_RANGE, oldest first, without merges."""
    log = _git(repo, "log", "--reverse", "--topo-order", "--no-merges", f"--format=%H{_FIELD}%s{_END}", rev_range)
    return [Commit(*record.strip().split(_FIELD)) for record in log.split(_END) if record.strip()]


def check_history(rev_range: str, repo: Path) -> list[str]:
    """What is wrong with the commits in REV_RANGE of REPO, one line each (empty when the history is fine)."""
    problems: list[str] = []
    state = Phase.NONE
    last_green: Commit | None = None
    for commit in _commits(rev_range, repo):
        if commit.kind == "test":
            if state is Phase.GREEN and last_green:
                problems.append(f"{last_green.label}: cycle has no refactor: before the next test:")
            state = Phase.RED
        elif commit.kind in ("feat", "fix"):
            if state in (Phase.NONE, Phase.DONE):
                problems.append(f"{commit.label}: has no test: before it in its cycle")
                state = Phase.DONE  # reported once: no second complaint that this cycle lacks a refactor:
            else:
                state, last_green = Phase.GREEN, commit
        elif commit.kind == "refactor" and state in (Phase.RED, Phase.GREEN):
            state = Phase.DONE
    if state is Phase.GREEN and last_green:
        problems.append(f"{last_green.label}: cycle has no refactor: before the end of the branch")
    return problems
