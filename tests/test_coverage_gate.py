"""The coverage gate (scripts/coverage_gate.py): a drop below the committed baseline must fail the run."""

import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

GATE = Path(__file__).resolve().parent.parent / "scripts" / "coverage_gate.py"


def coveragepy_report(lines: tuple[int, int], branches: tuple[int, int]) -> dict[str, object]:
    """A `coverage json` report: (covered, total) lines and branches."""
    return {
        "totals": {
            "covered_lines": lines[0],
            "num_statements": lines[1],
            "covered_branches": branches[0],
            "num_branches": branches[1],
        }
    }


def c8_report(lines: tuple[int, int], branches: tuple[int, int], files: tuple[str, ...] = ()) -> dict[str, object]:
    """A c8 / istanbul `json-summary` report."""
    total = {
        "lines": {"covered": lines[0], "total": lines[1]},
        "branches": {"covered": branches[0], "total": branches[1]},
    }
    return {"total": total, **dict.fromkeys(files, total)}


def run_gate(
    tmp_path: Path, baseline: Mapping[str, object] | None, reports: Mapping[str, Mapping[str, object]], *args: str
) -> subprocess.CompletedProcess[str]:
    baseline_file = tmp_path / "baseline.json"
    if baseline is not None:
        baseline_file.write_text(json.dumps(baseline))
    argv = [sys.executable, str(GATE), "--baseline", str(baseline_file), *args]
    for area, report in reports.items():
        kind = "c8" if "total" in report else "coveragepy"
        path = tmp_path / f"{area}.json"
        path.write_text(json.dumps(report))
        argv.append(f"{area}={kind}:{path}")
    return subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603


def test_passes_and_prints_line_and_branch_per_area_at_or_above_baseline(tmp_path: Path) -> None:
    baseline = {"svc": {"line": 80.0, "branch": 60.0}, "player": {"line": 90.0, "branch": 70.0}}
    result = run_gate(
        tmp_path, baseline, {"svc": coveragepy_report((80, 100), (6, 10)), "player": c8_report((95, 100), (8, 10))}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for expected in ("svc", "80.0%", "60.0%", "player", "95.0%"):
        assert expected in result.stdout


def test_fails_when_line_coverage_drops_below_the_baseline(tmp_path: Path) -> None:
    baseline = {"svc": {"line": 80.0, "branch": 60.0}}
    result = run_gate(tmp_path, baseline, {"svc": coveragepy_report((79, 100), (6, 10))})
    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert "svc" in output
    assert "line" in output


def test_fails_when_branch_coverage_drops_below_the_baseline(tmp_path: Path) -> None:
    baseline = {"svc": {"line": 80.0, "branch": 60.0}}
    result = run_gate(tmp_path, baseline, {"svc": coveragepy_report((90, 100), (5, 10))})
    assert result.returncode == 1
    assert "branch" in result.stdout + result.stderr


def test_fails_for_an_area_with_no_baseline(tmp_path: Path) -> None:
    result = run_gate(tmp_path, {}, {"svc": coveragepy_report((90, 100), (5, 10))})
    assert result.returncode == 1
    assert "no baseline" in result.stdout + result.stderr


def test_update_raises_the_baseline_but_never_lowers_it(tmp_path: Path) -> None:
    baseline = {"a": {"line": 50.0, "branch": 50.0}, "b": {"line": 90.0, "branch": 90.0}}
    reports = {"a": coveragepy_report((70, 100), (60, 100)), "b": coveragepy_report((80, 100), (95, 100))}
    result = run_gate(tmp_path, baseline, reports, "--update")
    assert result.returncode == 0, result.stdout + result.stderr
    saved = json.loads((tmp_path / "baseline.json").read_text())
    assert saved == {"a": {"line": 70.0, "branch": 60.0}, "b": {"line": 90.0, "branch": 95.0}}


def test_a_player_module_missing_from_the_report_fails(tmp_path: Path) -> None:
    """A module no test loads must appear in the report (as 0%), or the report is not counting it."""
    sources = tmp_path / "js"
    sources.mkdir()
    (sources / "loaded.ts").write_text("export const a = 1;\n")
    (sources / "unloaded.ts").write_text("export const b = 2;\n")
    (sources / "ambient.d.ts").write_text("declare const c: number;\n")
    baseline = {"player": {"line": 0.0, "branch": 0.0}}
    report = c8_report((1, 1), (0, 0), files=(str(sources / "loaded.js"),))
    result = run_gate(tmp_path, baseline, {"player": report}, "--expect-ts", str(sources))
    assert result.returncode == 1
    assert "unloaded" in result.stdout + result.stderr
    assert "ambient" not in result.stdout + result.stderr
