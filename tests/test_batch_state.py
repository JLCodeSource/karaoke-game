"""The batch runner's durable state (scripts/batch_runner.py): one record per (song, separation option)."""

import json
from pathlib import Path

from scripts.batch_runner import OptionState, SongState, StateFile

OPTIONS = ("fast", "high")


def entry(name: str = "Test Ensemble - Open Strings", path: str = "/music/open.wav") -> SongState:
    return SongState(name=name, path=path)


def test_a_missing_file_loads_as_an_empty_state(tmp_path: Path) -> None:
    assert StateFile(tmp_path / "state.json").load() == {}


def test_what_was_saved_loads_back_exactly(tmp_path: Path) -> None:
    song = entry()
    song.ref = "file:abc"
    song.song_id = "3f6c1e0e"
    song.options["fast"] = OptionState(state="running", started=12.5, requeues=1, reason="slow")
    file = StateFile(tmp_path / "state.json")
    file.save({song.name: song})
    assert StateFile(tmp_path / "state.json").load() == {song.name: song}


def test_saving_replaces_the_file_whole_and_leaves_no_temporary_file_behind(tmp_path: Path) -> None:
    file = StateFile(tmp_path / "state.json")
    file.save({"a": entry("a")})
    file.save({"b": entry("b")})
    assert list(json.loads((tmp_path / "state.json").read_text())["songs"]) == ["b"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.json", "state.txt"]  # the report, no temporary file


def test_ensure_adds_every_song_and_option_as_pending_without_touching_progress() -> None:
    known = entry("known")
    known.options["fast"] = OptionState(state="done")
    state = {"known": known}
    StateFile.ensure(state, [("known", "/k.wav"), ("new", "/n.wav")], OPTIONS)
    assert state["known"].options["fast"].state == "done"
    assert state["known"].options["high"].state == "pending"
    assert state["new"].path == "/n.wav"
    assert {name: o.state for name, o in state["new"].options.items()} == {"fast": "pending", "high": "pending"}
