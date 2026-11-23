"""The commit-msg hook (scripts/check_commit_msg.py) enforces the Conventional Commits rules in CLAUDE.md."""

import importlib.util
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_commit_msg.py"


def _load_check() -> Callable[[str], list[str]]:
    spec = importlib.util.spec_from_file_location("check_commit_msg", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    checker: Callable[[str], list[str]] = module.check
    return checker


check = _load_check()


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
