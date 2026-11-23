"""The commit-msg hook (scripts/check_commit_msg.py) enforces the Conventional Commits rules in CLAUDE.md."""

import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_commit_msg.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_commit_msg", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_module = _load()
check: Callable[[str], list[str]] = _module.check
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


@pytest.mark.parametrize("message", ["chore: WIP", "feat: wip on the importer", "WIP", "fix: fix stuff"])
def test_rejects_a_wip_subject(message: str) -> None:
    assert check(message) != []


def test_a_long_body_line_is_fine() -> None:
    assert check("feat: add a thing\n\n" + "why " * 60) == []


def test_main_accepts_a_good_message_file(tmp_path: Path) -> None:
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
    config = yaml.safe_load((SCRIPT.parent.parent / ".pre-commit-config.yaml").read_text())
    assert "commit-msg" in config["default_install_hook_types"]
    hooks = [hook for repo in config["repos"] for hook in repo["hooks"]]
    (hook,) = [hook for hook in hooks if "check_commit_msg.py" in hook.get("entry", "")]
    assert hook["stages"] == ["commit-msg"]
