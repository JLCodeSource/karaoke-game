"""The batch runner's status report and retry (scripts/batch_runner.py)."""

from pathlib import Path

from scripts.batch_runner import OptionState, SongState, StateFile, render_status, retry_failed

OPTIONS = ("fast", "high")


def song(name: str, **states: OptionState) -> SongState:
    return SongState(name=name, path=f"/music/{name}.wav", options=dict(states))


def sample() -> dict[str, SongState]:
    return {
        "A": song("A", fast=OptionState(state="done"), high=OptionState(state="done")),
        "B": song("B", fast=OptionState(state="done"), high=OptionState(state="running", started=5.0)),
        "C": song("C", fast=OptionState(state="failed", reason="HTTP 422: invalid manifest")),
    }


def test_status_counts_done_pending_and_failed_per_option_and_lists_the_failures() -> None:
    assert render_status(sample(), OPTIONS) == (
        "songs: 3\n"
        "option  done  pending  failed\n"
        "fast       2        0       1\n"
        "high       1        2       0\n"
        "\n"
        "failed:\n"
        "  C [fast]: HTTP 422: invalid manifest\n"
    )


def test_a_song_not_yet_in_the_state_counts_as_pending_for_every_option() -> None:
    state = {"A": song("A", fast=OptionState(state="done"))}
    assert "fast       1        0       0\nhigh       0        1       0\n" in render_status(state, OPTIONS)


def test_no_failures_means_no_failed_section() -> None:
    assert "failed:" not in render_status({"A": song("A", fast=OptionState(state="done"))}, OPTIONS)


def test_retry_puts_every_failed_option_back_to_pending_and_says_how_many() -> None:
    state = sample()
    state["C"].options["fast"].requeues = 1
    assert retry_failed(state) == 1
    assert state["C"].options["fast"] == OptionState()
    assert state["A"].options["fast"].state == "done"


def test_the_runner_writes_the_status_report_beside_the_state_file(tmp_path: Path) -> None:
    file = StateFile(tmp_path / "state.json")
    file.save(sample())
    assert (tmp_path / "state.txt").read_text().startswith("songs: 3\n")
