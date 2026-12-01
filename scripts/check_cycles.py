"""Pre-push and CI check: the commits of a branch follow test -> feat/fix -> refactor (AGENTS.md)."""

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePosixPath

_TYPE = re.compile(r"^(\w+)(?:\([^()\s]+\))?!?:")
_FIELD, _END = "\x1f", "\x1e"
CYCLE_KINDS = ("test", "feat", "fix", "refactor")  # docs:, chore: and ci: commits are not part of a cycle
_CHARACTERISATION = re.compile(r"characteri[sz]ation", re.IGNORECASE)
_TEST_NAMES = (re.compile(r"^test_(.+)\.py$"), re.compile(r"^(.+)_test\.py$"), re.compile(r"^(.+)\.(?:test|spec)\.\w+$"))
_FAILURE_OUTPUT = re.compile(r"fail|error|assert|traceback|exception|not ok|expected", re.IGNORECASE)


class Phase(Enum):
    """Where a branch stands in the cycle it is in."""

    NONE = "no cycle yet"
    RED = "test: seen"
    GREEN = "feat:/fix: seen"
    DONE = "refactor: seen"


@dataclass(frozen=True)
class FileChange:
    """One path a commit touches, and how many lines it adds there."""

    path: str
    added: int

    @property
    def is_test_file(self) -> bool:
        """A test by its name (test_*.py, *_test.py, *.test.*, *.spec.*) or by its folder (e2e/)."""
        return self.tested_name is not None or "e2e" in PurePosixPath(self.path).parts[:-1]

    @property
    def tested_name(self) -> str | None:
        """For a test file, the name of the module it tests (test_foo.py -> foo); None for any other file."""
        name = PurePosixPath(self.path).name
        return next((found.group(1) for pattern in _TEST_NAMES if (found := pattern.match(name))), None)


@dataclass(frozen=True)
class Commit:
    """A commit that is not a merge."""

    sha: str
    subject: str
    body: str
    changed: tuple[FileChange, ...]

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


def _git_succeeds(repo: Path, *args: str) -> bool:
    """Whether `git -C REPO ARGS` exits 0."""
    return subprocess.run(["git", "-C", str(repo), *args], check=False, capture_output=True).returncode == 0  # noqa: S603, S607 -- git from PATH


def _commit_of(record: str, repo: Path) -> Commit:
    """The Commit that one record of `git log` (hash, subject and body, split by _FIELD) describes."""
    sha, subject, body = record.split(_FIELD)
    numstat = _git(repo, "diff-tree", "--no-commit-id", "--numstat", "--no-renames", "-r", sha).splitlines()
    changed = []
    for line in numstat:
        added, _deleted, path = line.split("\t", 2)
        changed.append(FileChange(path, int(added) if added.isdigit() else 0))  # a binary file counts "-"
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
    elif commit.kind in ("fix", "feat") and all(change.is_test_file for change in commit.changed):
        problems.append(f"{commit.label}: {commit.kind}: changes only test files")
    if commit.kind == "test" and not _has_failure_output(commit.body):
        problems.append(f"{commit.label}: body has no failure output (or the word Characterisation)")
    return problems


def _has_failure_output(body: str) -> bool:
    if _CHARACTERISATION.search(body):
        return True
    text = "\n".join(line for line in body.splitlines() if not line.startswith(("Refs:", "Co-Authored-By:")))
    return _FAILURE_OUTPUT.search(text) is not None


def _adds_to_targets(refactor: Commit, tests: list[Commit]) -> list[str]:
    """Problems for a refactor: that follows TESTS (a cycle with no feat:/fix:) and adds code to what they target."""
    if any(_CHARACTERISATION.search(test.body) for test in tests):
        return []  # a characterisation test passes on arrival, and its seam goes in a refactor:
    changes = [change for test in tests for change in test.changed]
    stubs = {change.path for change in changes if not change.is_test_file}
    tested = {change.tested_name for change in changes}

    def targeted(change: FileChange) -> bool:
        """Whether CHANGE is a stub a test: committed, or the module a test file is named after."""
        return not change.is_test_file and (change.path in stubs or PurePosixPath(change.path).stem in tested)

    return [
        f"{refactor.label}: adds code to {change.path}, which the cycle's test: targets, with no feat:/fix: in the cycle"
        for change in refactor.changed
        if change.added and targeted(change)
    ]


class _Walk:
    """The commits of a branch, oldest first, run through the cycle state machine."""

    def __init__(self) -> None:
        self.problems: list[str] = []
        self.phase = Phase.NONE
        self.last_green: Commit | None = None
        self.tests: list[Commit] = []  # the test: commits of the cycle in progress

    def see(self, commit: Commit) -> None:
        if commit.kind not in CYCLE_KINDS:
            return
        self.problems += _own_problems(commit)
        if commit.kind == "test":
            self._test(commit)
        elif commit.kind == "refactor":
            self._refactor(commit)
        else:
            self._green(commit)

    def _test(self, commit: Commit) -> None:
        if self.phase is Phase.GREEN and self.last_green:
            self.problems.append(f"{self.last_green.label}: cycle has no refactor: before the next test:")
        if self.phase is not Phase.RED:  # a test: right after a test: corrects it and stays in the cycle
            self.tests = []
        self.tests.append(commit)
        self.phase = Phase.RED

    def _green(self, commit: Commit) -> None:
        if self.phase in (Phase.NONE, Phase.DONE):
            self.problems.append(f"{commit.label}: has no test: before it in its cycle")
            self.phase = Phase.DONE  # reported once: no second complaint that this cycle lacks a refactor:
        else:
            self.phase, self.last_green = Phase.GREEN, commit

    def _refactor(self, commit: Commit) -> None:
        if self.phase is Phase.RED:
            self.problems += _adds_to_targets(commit, self.tests)
        if self.phase in (Phase.RED, Phase.GREEN):
            self.phase = Phase.DONE

    def finish(self) -> list[str]:
        if self.phase is Phase.GREEN and self.last_green:
            self.problems.append(f"{self.last_green.label}: cycle has no refactor: before the end of the branch")
        return self.problems


def check_history(rev_range: str, repo: Path) -> list[str]:
    """What is wrong with the commits in REV_RANGE of REPO, one line each (empty when the history is fine)."""
    walk = _Walk()
    for commit in _commits(rev_range, repo):
        walk.see(commit)
    return walk.finish()


def pick_base(repo: Path, environ: Mapping[str, str]) -> str:
    """The ref a branch is compared with: BASE, else origin/dev, else origin/main (test-changed-lib.sh does the same)."""
    if environ.get("BASE"):
        return environ["BASE"]
    has_dev = _git_succeeds(repo, "rev-parse", "--verify", "-q", "refs/remotes/origin/dev")
    return "origin/dev" if has_dev else "origin/main"


def main(argv: list[str]) -> int:
    """Entry point: print what is wrong with the branch's commits and return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="compare HEAD with this ref (default: as scripts/test-changed.sh)")
    parser.add_argument("--range", dest="rev_range", help="check this git revision range instead of BASE..HEAD")
    args = parser.parse_args(argv)
    repo = Path.cwd()
    rev_range = args.rev_range or f"{args.base or pick_base(repo, os.environ)}..HEAD"
    try:
        problems = check_history(rev_range, repo)
    except subprocess.CalledProcessError as error:
        print(f"check_cycles: cannot read {rev_range}: {error.stderr.strip()}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"cycle check: {problem}", file=sys.stderr)
    if not problems:
        print(f"cycles ok ({rev_range})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
