"""The player's compiled JavaScript stays out of git: the build writes each frontend/js/X.js from its X.ts."""

from pathlib import Path

from tests.git_support import git

ROOT = Path(__file__).resolve().parent.parent


def tracked(pattern: str) -> set[str]:
    return set(git(ROOT, "ls-files", "--", pattern).splitlines())


def compiled() -> set[str]:
    """What the build writes for the TypeScript sources git tracks (a .d.ts has no output)."""
    return {f"{source.removesuffix('.ts')}.js" for source in tracked("frontend/js/*.ts") if not source.endswith(".d.ts")}


def test_no_compiled_file_is_tracked_beside_its_source() -> None:
    assert sorted(compiled() & tracked("frontend/js/*.js")) == []


def test_every_compiled_file_is_ignored() -> None:
    outputs = compiled()
    ignored = set(git(ROOT, "check-ignore", "--no-index", "--", *sorted(outputs)).splitlines())
    assert sorted(outputs - ignored) == []
