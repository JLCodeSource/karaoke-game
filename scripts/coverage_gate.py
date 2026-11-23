#!/usr/bin/env python3
"""Print line and branch coverage per area and fail when an area drops below its committed baseline (a ratchet).

    coverage_gate.py [--baseline FILE] [--update] [--expect-ts DIR]... AREA=KIND:REPORT...

KIND is `coveragepy` (`coverage json`, the services) or `c8` (`c8 --reporter=json-summary`, the player).
--update raises the baseline to what was measured, never lowers it. --expect-ts DIR fails when a .ts module in DIR
has no entry in a c8 report: a module that no test loads must show up there (as 0%), not vanish from the total.
Exit 0 when every area is at or above its baseline, 1 when one is below (or has none), 2 on a usage error.
"""

import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_BASELINE = Path(__file__).resolve().parent.parent / "coverage-baseline.json"
METRICS = ("line", "branch")


def percent(covered: int, total: int) -> float:
    """Nothing to cover (no branches, say) is fully covered."""
    return 100.0 if total == 0 else 100.0 * covered / total


C8_KEYS = {"line": "lines", "branch": "branches"}


def read_report(kind: str, report: dict[str, object]) -> dict[str, float]:
    if kind == "coveragepy":
        totals = report["totals"]
        assert isinstance(totals, dict)
        return {
            "line": percent(totals["covered_lines"], totals["num_statements"]),
            "branch": percent(totals.get("covered_branches", 0), totals.get("num_branches", 0)),
        }
    total = report["total"]
    assert isinstance(total, dict)
    return {m: percent(total[key]["covered"], total[key]["total"]) for m, key in C8_KEYS.items()}


def unlisted_modules(report: dict[str, object], directories: list[str]) -> list[str]:
    """The .ts modules in the directories that a c8 report has no entry for (its keys are the compiled .js paths)."""
    listed = {str(Path(name).resolve()) for name in report if name != "total"}
    missing = []
    for directory in directories:
        for source in sorted(Path(directory).resolve().rglob("*.ts")):
            if source.name.endswith(".d.ts"):
                continue
            if str(source.with_suffix(".js")) not in listed:
                missing.append(str(source))
    return missing


def floor2(value: float) -> float:
    return math.floor(value * 100 + 1e-9) / 100


def check_area(area: str, values: dict[str, float], floor: dict[str, float] | None, baseline_name: str) -> list[str]:
    if floor is None:
        return [f"{area}: no baseline in {baseline_name} (run with --update to record one)"]
    return [
        f"{area}: {metric} coverage {values[metric]:.2f}% is below the baseline {floor[metric]:.2f}%"
        for metric in METRICS
        if values[metric] + 1e-9 < floor[metric]
    ]


def raise_baseline(baseline: dict[str, dict[str, float]], measured: dict[str, dict[str, float]]) -> None:
    for area, values in measured.items():
        old = baseline.get(area, dict.fromkeys(METRICS, 0.0))
        baseline[area] = {m: max(old[m], floor2(values[m])) for m in METRICS}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--update", action="store_true", help="raise the baseline to the measured coverage")
    parser.add_argument("--expect-ts", action="append", default=[], metavar="DIR")
    parser.add_argument("areas", nargs="+", metavar="AREA=KIND:REPORT")
    args = parser.parse_args(argv)

    baseline: dict[str, dict[str, float]] = json.loads(args.baseline.read_text()) if args.baseline.exists() else {}
    failures: list[str] = []
    measured: dict[str, dict[str, float]] = {}
    print(f"{'area':<20}{'line':>9}{'branch':>9}   {'baseline line':>13}{'branch':>9}")
    for spec in args.areas:
        area, _, rest = spec.partition("=")
        kind, _, path = rest.partition(":")
        if not (area and kind in ("coveragepy", "c8") and path):
            parser.error(f"expected AREA=coveragepy|c8:REPORT, got {spec!r}")
        report = json.loads(Path(path).read_text())
        values = measured[area] = read_report(kind, report)
        floor = baseline.get(area)
        base = "no baseline" if floor is None else f"{floor['line']:>12.1f}%{floor['branch']:>8.1f}%"
        print(f"{area:<20}{values['line']:>8.1f}%{values['branch']:>8.1f}%   {base}")
        if kind == "c8":
            failures += [
                f"{area}: {m} has no coverage entry (a module no test loads must count as 0%)"
                for m in unlisted_modules(report, args.expect_ts)
            ]
        if not args.update:
            failures += check_area(area, values, floor, args.baseline.name)

    if failures:
        print("\ncoverage gate FAILED:", *failures, sep="\n  ", file=sys.stderr)
        return 1
    if args.update:
        raise_baseline(baseline, measured)
        args.baseline.write_text(json.dumps(dict(sorted(baseline.items())), indent=2) + "\n")
        print(f"baseline raised in {args.baseline.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
