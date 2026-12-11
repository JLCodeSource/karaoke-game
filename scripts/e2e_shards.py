"""Which browser specs each e2e shard runs (scripts/test-changed.sh): each shard has a compose stack of its own, so the
specs, which share one stack's state, run side by side. They are split by how long each took (SECONDS_FILE), so that the
shards finish together.

    python3 scripts/e2e_shards.py COUNT [HEAD_START]   one line per shard: its specs, as Playwright takes them
"""

import json
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
# Spec file name -> seconds its tests took in a passing run. Only the balance depends on it: a spec that is missing still
# runs, counted as UNKNOWN_SECONDS.
SECONDS_FILE = FRONTEND / "e2e" / "durations.json"
UNKNOWN_SECONDS = 60


def split(specs: list[str], seconds: dict[str, int], count: int, head_start: int = 0) -> list[list[str]]:
    """SPECS in COUNT groups that finish together, by their recorded SECONDS. The first group starts HEAD_START late."""
    groups: list[list[str]] = [[] for _ in range(count)]
    busy = [head_start] + [0] * (count - 1)

    def took(spec: str) -> int:
        return seconds.get(spec, UNKNOWN_SECONDS)

    for spec in sorted(specs, key=lambda name: (-took(name), name)):
        least = busy.index(min(busy))
        groups[least].append(spec)
        busy[least] += took(spec)
    return [group for group in groups if group]


def main(argv: list[str]) -> None:
    count, head_start = int(argv[0]), int(argv[1]) if len(argv) > 1 else 0
    specs = sorted(path.name for path in (FRONTEND / "e2e" / "specs").glob("*.spec.mjs"))
    for group in split(specs, json.loads(SECONDS_FILE.read_text()), count, head_start):
        print(" ".join(f"e2e/specs/{name}" for name in group))


if __name__ == "__main__":
    main(sys.argv[1:])
