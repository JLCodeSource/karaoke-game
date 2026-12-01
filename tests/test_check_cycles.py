"""scripts/check_cycles.py walks a branch's commits and fails when a cycle breaks test -> feat/fix -> refactor.

Every history here is built in a temp repo: `main` holds the base, `feature` the commits under test.
"""

import importlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from tests.git_support import GIT_ENV_VARS, commit, git, init_repo
from tests.script_support import ROOT, load_script

if TYPE_CHECKING:
    from types import ModuleType

_module = load_script("check_cycles")
check_history: Callable[[str, Path], list[str]] = _module.check_history
pick_base: Callable[[Path, Mapping[str, str]], str] = _module.pick_base
main: Callable[[list[str]], int] = _module.main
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


def test_a_feat_that_changes_only_a_test_file_fails(repo: Path) -> None:
    red(repo)
    sha = commit(repo, "feat: nothing but a test", {"tests/test_case1.py": "# more\n"})
    refactor(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "changes only test files" in found


def test_a_refactor_that_changes_only_test_files_is_fine(repo: Path) -> None:
    """AGENTS.md lets a refactor tidy duplicated test setup: it is real code even when no production file changes."""
    red(repo)
    green(repo)
    commit(
        repo, "refactor: tests use the shared fakes", {"tests/test_case1.py": "# reshuffled\n", "tests/test_other.py": "# x\n"}
    )
    assert problems(repo) == []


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


def _origin(repo: Path, name: str) -> None:
    """Make refs/remotes/origin/NAME point at where `main` is."""
    git(repo, "update-ref", f"refs/remotes/origin/{name}", "main")


def test_the_base_is_the_base_variable_when_set(repo: Path) -> None:
    _origin(repo, "dev")
    assert pick_base(repo, {"BASE": "origin/release"}) == "origin/release"


def test_the_base_is_origin_dev_when_there_is_one(repo: Path) -> None:
    _origin(repo, "dev")
    _origin(repo, "main")
    assert pick_base(repo, {}) == "origin/dev"


def test_the_base_is_origin_main_without_a_dev(repo: Path) -> None:
    _origin(repo, "main")
    assert pick_base(repo, {}) == "origin/main"


@pytest.fixture
def inside(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The repo, as the current directory, with what git exports to a hook removed and no BASE."""
    for name in (*GIT_ENV_VARS, "BASE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(repo)
    return repo


def test_main_fails_and_names_the_commit_and_the_rule(
    inside: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BASE", "main")
    sha = green(inside)
    assert main([]) == 1
    err = capsys.readouterr().err
    assert sha[:7] in err
    assert "no test: before it" in err


def test_main_passes_a_clean_branch_against_origin_dev(inside: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _origin(inside, "dev")
    red(inside)
    green(inside)
    refactor(inside)
    assert main([]) == 0
    assert "cycles ok" in capsys.readouterr().out


def test_main_takes_a_base_and_a_range(inside: Path) -> None:
    green(inside)
    assert main(["--base", "HEAD"]) == 0  # nothing after HEAD
    assert main(["--range", "main..HEAD"]) == 1


def test_main_says_when_the_base_is_missing(inside: Path, capsys: pytest.CaptureFixture[str]) -> None:
    green(inside)
    assert main(["--base", "origin/nowhere"]) == 2
    assert "origin/nowhere" in capsys.readouterr().err


def test_a_file_in_an_e2e_folder_is_a_test_file(repo: Path) -> None:
    """frontend/e2e/night.mjs is a browser test, though its name says nothing."""
    red(repo)
    green(repo)
    sha = commit(repo, "fix: loosen the browser test", {"frontend/e2e/night.mjs": "// looser\n"})
    refactor(repo)
    (found,) = problems(repo)
    assert sha[:7] in found
    assert "changes only test files" in found


def test_a_refactor_that_extends_the_e2e_test_a_test_commit_changed_is_not_a_feature(repo: Path) -> None:
    commit(repo, "chore: add the code and the browser test", {"case1.py": "x = 1\n", "frontend/e2e/night.mjs": "// a\n"})
    commit(repo, f"test: browser test\n\n{FAILURE}", {"frontend/e2e/night.mjs": "// a\n// b\n"})
    green(repo, 2)
    commit(repo, "refactor: tidy", {"case1.py": "x = 5\n", "frontend/e2e/night.mjs": "// a\n// b\n// c\n"})
    assert problems(repo) == []


def test_a_refactor_that_only_extends_the_e2e_test_in_a_cycle_without_a_feat_is_fine(repo: Path) -> None:
    commit(repo, "chore: add the browser test", {"frontend/e2e/night.mjs": "// a\n"})
    commit(repo, f"test: browser test\n\n{FAILURE}", {"frontend/e2e/night.mjs": "// a\n// b\n"})
    commit(repo, "refactor: tidy", {"frontend/e2e/night.mjs": "// a\n// b\n// c\n"})
    assert problems(repo) == []


def test_a_refactor_that_adds_the_feature_to_a_stubbed_typescript_module_fails(repo: Path) -> None:
    """The #207 shape: a test: stubs tv.ts and tests it in tv.test.ts; a refactor: then adds many lines, with no feat:."""
    commit(repo, "chore: add the tv page", {"frontend/js/tv.ts": "export const a = 1;\n", "frontend/tv.html": "<p></p>\n"})
    commit(
        repo,
        f"test: the TV shows the remote as a QR code\n\nStub: remoteLink in tv.ts.\n\n{FAILURE}",
        {
            "frontend/js/tv.ts": "export const a = 1;\nexport function remoteLink(): string { return ''; }\n",
            "frontend/tests/tv.test.ts": "// t\n",
        },
    )
    sha = commit(
        repo,
        "refactor: the TV page reads its setting through one helper",
        {
            "frontend/js/tv.ts": "export const a = 1;\n" + "export const b = 2;\n" * 18,
            "frontend/tv.html": "<p></p>\n" * 14,
            "frontend/js/tv-page.ts": "// page\n" * 18,
        },
    )
    found = problems(repo)
    assert found
    assert all(sha[:7] in line and "adds code to" in line for line in found)
    joined = "\n".join(found)
    assert "adds code to frontend/js/tv.ts," in joined
    assert "adds code to frontend/tv.html," in joined


def _yaml(name: str) -> dict[str, object]:
    yaml: ModuleType = importlib.import_module("yaml")  # no stubs installed
    return cast("dict[str, object]", yaml.safe_load((ROOT / name).read_text()))


def test_pre_commit_runs_the_check_before_every_push() -> None:
    repos = cast("list[dict[str, list[dict[str, object]]]]", _yaml(".pre-commit-config.yaml")["repos"])
    (hook,) = [hook for repo in repos for hook in repo["hooks"] if "check_cycles.py" in str(hook.get("entry", ""))]
    assert hook["stages"] == ["pre-push"]
    assert hook["pass_filenames"] is False
    assert hook["always_run"] is True


def test_ci_runs_the_check_on_pull_requests_into_dev() -> None:
    jobs = cast("dict[str, dict[str, list[dict[str, str]]]]", _yaml(".github/workflows/ci.yml")["jobs"])
    (step,) = [step for step in jobs["fast"]["steps"] if "check_cycles.py" in step.get("run", "")]
    assert "pull_request" in step["if"]
    assert "'dev'" in step["if"]
    assert "--base origin/dev" in step["run"]
