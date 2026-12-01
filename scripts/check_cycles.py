"""Pre-push and CI check: the commits of a branch follow test -> feat/fix -> refactor (AGENTS.md)."""

import re
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

_TYPE = re.compile(r"^(\w+)(?:\([^()\s]+\))?!?:")
_FIELD, _END = "\x1f", "\x1e"
CYCLE_KINDS = ("test", "feat", "fix", "refactor")  # docs:, chore: and ci: commits are not part of a cycle
_CHARACTERISATION = re.compile(r"characteri[sz]ation", re.IGNORECASE)
_FAILURE_OUTPUT = re.compile(r"fail|error|assert|traceback|exception|not ok|expected", re.IGNORECASE)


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
    body: str
    changed: tuple[str, ...]  # the paths the commit touches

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


def _commit_of(record: str, repo: Path) -> Commit:
    """The Commit that one record of `git log` (hash, subject and body, split by _FIELD) describes."""
    sha, subject, body = record.split(_FIELD)
    changed = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).split()
    return Commit(sha, subject, body, tuple(changed))


def _commits(rev_range: str, repo: Path) -> list[Commit]:
    """The commits of REV_RANGE, oldest first, without merges."""
    log = _git(repo, "log", "--reverse", "--topo-order", "--no-merges", f"--format=%H{_FIELD}%s{_FIELD}%b{_END}", rev_range)
    # Not strip(): the field separator counts as whitespace, and an empty body ends in one
    return [_commit_of(record.strip("\n"), repo) for record in log.split(_END) if record.strip("\n")]


def _own_problems(commit: Commit) -> list[str]:
    """What is wrong with one commit on its own, whatever its place in the cycle."""
    problems = []
    if not commit.changed:
        problems.append(f"{commit.label}: is empty (no file changes)")
    if commit.kind == "test" and not _has_failure_output(commit.body):
        problems.append(f"{commit.label}: body has no failure output (or the word Characterisation)")
    return problems


def _has_failure_output(body: str) -> bool:
    if _CHARACTERISATION.search(body):
        return True
    text = "\n".join(line for line in body.splitlines() if not line.startswith(("Refs:", "Co-Authored-By:")))
    return _FAILURE_OUTPUT.search(text) is not None


def check_history(rev_range: str, repo: Path) -> list[str]:
    """What is wrong with the commits in REV_RANGE of REPO, one line each (empty when the history is fine)."""
    problems: list[str] = []
    state = Phase.NONE
    last_green: Commit | None = None
    for commit in _commits(rev_range, repo):
        if commit.kind not in CYCLE_KINDS:
            continue
        problems += _own_problems(commit)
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
