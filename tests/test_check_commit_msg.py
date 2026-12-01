"""The commit-msg hook (scripts/check_commit_msg.py) enforces the Conventional Commits rules in CLAUDE.md."""

import importlib
import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

from tests.git_support import GIT_ENV_VARS, commit, init_repo, write_files

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_commit_msg.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_commit_msg", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_module = _load()
check: Callable[..., list[str]] = _module.check
main: Callable[[list[str]], int] = _module.main


@pytest.mark.parametrize(
    "message",
    [
        "feat: import chosen songs into the catalog",
        "test(hook): reject a bad type\n\nFailure output here.\n\nRefs: karaoke-4mw.2",
        "fix(player)!: stop the lyrics drifting",
        "refactor: share the synth fixture",
        "docs: add the close-off step",
        "chore: bump ruff",
        "ci: run the fast tier on dev",
        "test: pin the commit-msg rules (bad type, long subject, WIP, merge)",  # talks about WIP, is not WIP
        "feat: " + "x" * 66,  # exactly 72 characters
        "feat: add a thing\n# Please enter the commit message\n# lines starting with # are ignored",
    ],
)
def test_accepts_a_good_message(message: str) -> None:
    assert check(message) == []


@pytest.mark.parametrize(
    "message",
    [
        "Merge pull request #95 from JLCodeSource/chore/engineering-process\n\nchore: add the process",
        "Merge branch 'dev' into feat/commit-msg-hook",
        "Merge remote-tracking branch 'origin/dev' into feat/x",
    ],
)
def test_accepts_a_merge_commit(message: str) -> None:
    assert check(message) == []


@pytest.mark.parametrize(
    "message",
    [
        "update: change the thing",
        "Feat: capitalised type",
        "feature: add a thing",
        "add a thing without a type",
        "feat:no space after the colon",
        "feat: ",
        "",
    ],
)
def test_rejects_a_type_outside_the_allowed_list(message: str) -> None:
    assert check(message) != []


def test_rejects_a_subject_of_73_characters() -> None:
    assert check("feat: " + "x" * 67) != []


@pytest.mark.parametrize("message", ["chore: WIP", "feat: wip on the importer", "WIP", "wip: more", "fix: fix stuff"])
def test_rejects_a_wip_subject(message: str) -> None:
    assert check(message) != []


def test_a_long_body_line_is_fine() -> None:
    assert check("feat: add a thing\n\n" + "why " * 60) == []


def test_main_accepts_a_good_message_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = init_repo(tmp_path / "repo")
    write_files(repo, {"app.py": "x = 1\n"})
    monkeypatch.chdir(repo)  # the hook reads the staged diff of the repo it runs in
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("feat: add a thing\n")
    assert main([str(message_file)]) == 0


def test_main_rejects_a_bad_message_file_and_says_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("WIP\n")
    assert main([str(message_file)]) == 1
    assert "commit message rejected" in capsys.readouterr().err


def test_main_needs_the_message_file() -> None:
    assert main([]) == 2


def test_pre_commit_installs_the_hook() -> None:
    yaml: ModuleType = importlib.import_module("yaml")  # no stubs installed
    config: dict[str, object] = yaml.safe_load((SCRIPT.parent.parent / ".pre-commit-config.yaml").read_text())
    assert "commit-msg" in cast("list[str]", config["default_install_hook_types"])
    repos = cast("list[dict[str, list[dict[str, object]]]]", config["repos"])
    hooks = [hook for repo in repos for hook in repo["hooks"]]
    (hook,) = [hook for hook in hooks if "check_commit_msg.py" in str(hook.get("entry", ""))]
    assert hook["stages"] == ["commit-msg"]


@pytest.mark.parametrize("message", ["feat: add a thing", "test: pin a thing\n\nFailed.", "docs: reword", "chore: bump ruff"])
def test_rejects_an_empty_commit_of_any_type(message: str) -> None:
    assert any("empty" in problem for problem in check(message, empty=True))


def test_rejects_an_empty_refactor_and_says_so() -> None:
    assert any("refactor" in problem and "empty" in problem for problem in check("refactor: tidy", empty=True))


def test_an_empty_merge_commit_is_fine() -> None:
    assert check("Merge branch 'dev' into feat/x", empty=True) == []


def _hook_in(repo: Path, message: str, monkeypatch: pytest.MonkeyPatch) -> int:
    """Run the hook the way git does: from the repo, with the message in a file."""
    for name in GIT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(repo)
    message_file = repo / "COMMIT_EDITMSG"
    message_file.write_text(message)
    return main([str(message_file)])


def _repo_with_a_file(tmp_path: Path) -> Path:
    repo = init_repo(tmp_path / "repo")
    commit(repo, "chore: start", {"app.py": "x = 1\n"})
    return repo


def test_hook_rejects_an_empty_refactor_in_a_real_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo_with_a_file(tmp_path)
    assert _hook_in(repo, "refactor: tidy\n", monkeypatch) == 1
    assert "empty refactor" in capsys.readouterr().err


def test_hook_accepts_a_refactor_with_a_staged_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo_with_a_file(tmp_path)
    write_files(repo, {"app.py": "x = 2\n"})
    assert _hook_in(repo, "refactor: name the constant\n", monkeypatch) == 0


def test_hook_accepts_the_first_commit_of_a_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = init_repo(tmp_path / "fresh")
    write_files(repo, {"app.py": "x = 1\n"})
    assert _hook_in(repo, "chore: start\n", monkeypatch) == 0


def test_hook_leaves_an_amend_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An amend that only rewords stages nothing, but the commit still holds its files."""
    repo = _repo_with_a_file(tmp_path)
    monkeypatch.setenv("GIT_REFLOG_ACTION", "commit (amend)")
    assert _hook_in(repo, "refactor: reworded\n", monkeypatch) == 0


def test_hook_warns_about_a_refactor_that_only_changes_whitespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo_with_a_file(tmp_path)
    write_files(repo, {"app.py": "x   =   1\n"})
    assert _hook_in(repo, "refactor: respace\n", monkeypatch) == 0
    assert "warning" in capsys.readouterr().err


def test_hook_outside_a_repo_checks_only_the_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _hook_in(tmp_path, "refactor: tidy\n", monkeypatch) == 0
