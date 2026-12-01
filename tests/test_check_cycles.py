"""scripts/check_cycles.py walks a branch's commits and fails when a cycle breaks test -> feat/fix -> refactor.

Every history here is built in a temp repo: `main` holds the base, `feature` the commits under test.
"""

import importlib.util
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.git_support import commit, git, init_repo

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_cycles.py"


def _load() -> Callable[[str, Path], list[str]]:
    spec = importlib.util.spec_from_file_location("check_cycles", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    check: Callable[[str, Path], list[str]] = module.check_history
    return check


check_history = _load()
FAILURE = "FAILED tests/test_app.py::test_it - assert 1 == 2"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = init_repo(tmp_path / "repo")
    commit(path, "chore: base", {"README.md": "base\n"})
    git(path, "switch", "-q", "-c", "feature")
    return path


def red(repo: Path, n: int = 1, body: str = FAILURE) -> str:
    return commit(repo, f"test: case {n}\n\n{body}", {f"tests/test_case{n}.py": f"# case {n}\n"})


def green(repo: Path, n: int = 1, kind: str = "feat") -> str:
    return commit(repo, f"{kind}: case {n}", {f"case{n}.py": "x = 1\n"})


def refactor(repo: Path, n: int = 1) -> str:
    return commit(repo, f"refactor: tidy case {n}", {f"case{n}.py": "x = 2\n"})


def problems(repo: Path) -> list[str]:
    return check_history("main..HEAD", repo)


def test_a_clean_cycle_passes(repo: Path) -> None:
    red(repo)
    green(repo)
    refactor(repo)
    assert problems(repo) == []


def test_several_clean_cycles_pass(repo: Path) -> None:
    for n in (1, 2, 3):
        red(repo, n)
        green(repo, n, "fix" if n == 2 else "feat")
        refactor(repo, n)
    assert problems(repo) == []


def test_a_feat_with_no_test_before_it_fails(repo: Path) -> None:
    sha = green(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "feat: case 1" in found
    assert "no test: before it" in found


def test_a_fix_after_a_finished_cycle_needs_its_own_test(repo: Path) -> None:
    red(repo)
    green(repo)
    refactor(repo)
    sha = green(repo, 2, "fix")
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "no test: before it" in found


def test_a_cycle_with_no_refactor_before_the_next_test_fails(repo: Path) -> None:
    red(repo, 1)
    first_green = green(repo, 1)
    red(repo, 2)
    green(repo, 2)
    refactor(repo, 2)
    (found,) = problems(repo)
    assert first_green[:7] in found
    assert "no refactor: before the next test:" in found


def test_a_branch_that_ends_without_a_refactor_fails(repo: Path) -> None:
    red(repo)
    sha = green(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "no refactor:" in found


def test_a_test_that_corrects_the_previous_test_stays_in_the_cycle(repo: Path) -> None:
    red(repo, 1)
    red(repo, 2)
    green(repo)
    refactor(repo)
    assert problems(repo) == []


def test_docs_chore_and_ci_commits_do_not_break_a_cycle(repo: Path) -> None:
    commit(repo, "chore: bump", {"pins.txt": "1\n"})
    red(repo)
    commit(repo, "docs: explain", {"docs/a.md": "a\n"})
    green(repo)
    commit(repo, "ci: run it", {".github/ci.yml": "a\n"})
    refactor(repo)
    assert problems(repo) == []


def test_a_merge_of_the_base_is_skipped_and_so_is_what_it_brings(repo: Path) -> None:
    red(repo)
    green(repo)
    git(repo, "switch", "-q", "main")
    commit(repo, "feat: from dev with no test here", {"dev.py": "x = 1\n"})
    git(repo, "switch", "-q", "feature")
    refactor(repo)
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge branch 'main' into feature", "main")
    assert problems(repo) == []


def test_a_test_whose_body_has_no_failure_output_fails(repo: Path) -> None:
    sha = red(repo, body="Adds a test for the importer.\n\nRefs: karaoke-1")
    green(repo)
    refactor(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "no failure output" in found


@pytest.mark.parametrize("body", ["Characterisation of the importer today.", "characterization of the importer"])
def test_a_characterisation_test_needs_no_failure_output(repo: Path, body: str) -> None:
    red(repo, body=body)
    refactor(repo)
    assert problems(repo) == []


@pytest.mark.parametrize("kind", ["test", "feat", "fix", "refactor"])
def test_an_empty_commit_fails_whatever_its_type(repo: Path, kind: str) -> None:
    if kind == "test":
        sha = commit(repo, f"test: case 1\n\n{FAILURE}")
        green(repo)
        refactor(repo)
    elif kind == "refactor":
        red(repo)
        green(repo)
        sha = commit(repo, "refactor: nothing")
    else:
        red(repo)
        sha = commit(repo, f"{kind}: nothing")
        refactor(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "is empty" in found


def test_an_empty_docs_commit_is_not_checked(repo: Path) -> None:
    red(repo)
    green(repo)
    refactor(repo)
    commit(repo, "docs: note")
    assert problems(repo) == []


def test_a_fix_that_changes_only_a_test_file_fails(repo: Path) -> None:
    red(repo)
    sha = commit(repo, "fix: loosen the test", {"tests/test_case1.py": "# looser\n"})
    refactor(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "changes only test files" in found


def test_a_refactor_that_changes_only_a_test_file_fails(repo: Path) -> None:
    red(repo)
    green(repo)
    sha = commit(repo, "refactor: reshuffle the test", {"tests/test_case1.py": "# reshuffled\n"})
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "changes only test files" in found


@pytest.mark.parametrize(
    "files",
    [
        {"case1.py": "x = 3\n", "tests/test_case1.py": "# reshuffled\n"},
        {"tests/support.py": "def helper() -> None: ...\n"},
    ],
)
def test_a_refactor_with_code_or_a_test_helper_is_fine(repo: Path, files: dict[str, str]) -> None:
    red(repo)
    green(repo)
    commit(repo, "refactor: share setup", files)
    assert problems(repo) == []


def _add_target(repo: Path, extra: dict[str, str] | None = None, body: str = FAILURE) -> None:
    """A repo whose case1.py exists, then a test: for it (and EXTRA files, such as a stub it names)."""
    commit(repo, "chore: add case1", {"case1.py": "x = 1\n"})
    commit(repo, f"test: case 1\n\n{body}", {"tests/test_case1.py": "# case 1\n", **(extra or {})})


def test_a_refactor_that_adds_code_to_the_file_a_test_targets_fails(repo: Path) -> None:
    """The #207 case: the feature went in under a refactor: label, so the cycle has no feat:."""
    _add_target(repo)
    sha = commit(repo, "refactor: tidy", {"case1.py": "x = 1\ny = 2\n"})
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "adds code to case1.py" in found
    assert "no feat:/fix: in the cycle" in found


def test_a_refactor_that_adds_code_to_a_stub_the_test_names_fails(repo: Path) -> None:
    _add_target(repo, {"pkg/stubbed.py": "def run() -> None: ...\n"})
    sha = commit(repo, "refactor: tidy", {"pkg/stubbed.py": "def run() -> None:\n    print(1)\n"})
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "adds code to pkg/stubbed.py" in found


def test_a_refactor_that_adds_code_after_a_feat_is_fine(repo: Path) -> None:
    _add_target(repo)
    commit(repo, "feat: case 1", {"case1.py": "x = 1\ny = 2\n"})
    commit(repo, "refactor: tidy", {"case1.py": "x = 1\ny = 2\nz = 3\n"})
    assert problems(repo) == []


def test_a_refactor_that_adds_a_seam_after_a_characterisation_test_is_fine(repo: Path) -> None:
    _add_target(repo, body="Characterisation of case1.")
    commit(repo, "refactor: add the seam the test needs", {"case1.py": "x = 1\ny = 2\n"})
    assert problems(repo) == []


def test_a_refactor_that_only_removes_code_from_the_target_is_fine(repo: Path) -> None:
    commit(repo, "chore: add case1", {"case1.py": "x = 1\ny = 2\n"})
    commit(repo, f"test: case 1\n\n{FAILURE}", {"tests/test_case1.py": "# case 1\n"})
    commit(repo, "refactor: drop y", {"case1.py": "x = 1\n"})
    assert problems(repo) == []
