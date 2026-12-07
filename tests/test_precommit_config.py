"""`.pre-commit-config.yaml`: every mypy hook runs once, alone, so concurrent runs can't corrupt one mypy cache (pf-dyd)."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def mypy_hooks() -> dict[str, dict[str, object]]:
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    all_hooks = [hook for repo in config["repos"] for hook in repo["hooks"]]
    return {str(hook["id"]): hook for hook in all_hooks if str(hook["id"]).startswith("mypy-")}


def test_there_is_a_mypy_hook_per_service_and_one_for_the_repo_scripts() -> None:
    assert set(mypy_hooks()) == {
        "mypy-karaoke-app",
        "mypy-separation-service",
        "mypy-notes-service",
        "mypy-mcp-service",
        "mypy-repo-scripts",
    }


def violating(setting: str, *, wanted: bool) -> set[str]:
    return {name for name, hook in mypy_hooks().items() if hook.get(setting) is not wanted}


def test_mypy_hooks_get_no_filenames() -> None:
    """With filenames, pre-commit splits them into batches and runs `mypy .` once per batch, all at once."""
    assert violating("pass_filenames", wanted=False) == set()


def test_mypy_hooks_run_serially() -> None:
    """Parallel mypy runs share one .mypy_cache: on a cold cache one of them dies with INTERNAL ERROR."""
    assert violating("require_serial", wanted=True) == set()
