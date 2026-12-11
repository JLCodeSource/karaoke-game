"""scripts/e2e_shards.py: the browser specs go to shards (each its own stack) so that the shards finish together."""

import subprocess
import sys
from itertools import chain
from pathlib import Path

from scripts.e2e_shards import split

ROOT = Path(__file__).resolve().parents[1]
SPECS = ["a.spec.mjs", "b.spec.mjs", "c.spec.mjs", "d.spec.mjs", "e.spec.mjs"]
SECONDS = {"a.spec.mjs": 100, "b.spec.mjs": 60, "c.spec.mjs": 50, "d.spec.mjs": 40, "e.spec.mjs": 30}


def test_one_shard_runs_every_spec() -> None:
    assert [sorted(group) for group in split(SPECS, SECONDS, 1)] == [SPECS]


def test_the_longest_specs_are_placed_first_each_with_the_least_busy_shard() -> None:
    groups = split(SPECS, SECONDS, 2)
    assert [sorted(group) for group in groups] == [["a.spec.mjs", "d.spec.mjs"], ["b.spec.mjs", "c.spec.mjs", "e.spec.mjs"]]


def test_a_first_shard_that_starts_late_gets_less_to_do() -> None:
    first, second = split(SPECS, SECONDS, 2, head_start=200)
    assert sum(SECONDS[s] for s in first) < sum(SECONDS[s] for s in second)
    assert sorted(first + second) == SPECS


def test_a_spec_with_no_recorded_time_still_runs() -> None:
    assert sorted(chain.from_iterable(split([*SPECS, "new.spec.mjs"], SECONDS, 3))) == [*SPECS, "new.spec.mjs"]


def test_no_shard_is_left_empty_when_there_are_fewer_specs_than_shards() -> None:
    assert split(["a.spec.mjs"], SECONDS, 3) == [["a.spec.mjs"]]


def test_the_command_prints_a_line_per_shard_covering_every_spec_in_the_folder() -> None:
    result = subprocess.run(  # noqa: S603 -- the script under test
        [sys.executable, "scripts/e2e_shards.py", "3"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    groups = [line.split() for line in result.stdout.splitlines()]
    assert len(groups) == 3
    on_disk = sorted(f"e2e/specs/{p.name}" for p in (ROOT / "frontend/e2e/specs").glob("*.spec.mjs"))
    assert sorted(chain.from_iterable(groups)) == on_disk


def test_each_shard_writes_its_results_to_its_own_folder() -> None:
    """Playwright empties its output folder before a run, so shards sharing one would delete each other's traces."""
    config = (ROOT / "frontend/e2e/playwright.config.mjs").read_text()
    (results,) = [line for line in config.splitlines() if line.startswith("const results = ")]
    assert "process.env.E2E_SHARD" in results
