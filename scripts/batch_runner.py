#!/usr/bin/env python3
"""Process a song list through every separation option, one at a time, and resume after any stop.

    uv run python -m scripts.batch_runner run --list matches.tsv --state batch-state.json
    uv run python -m scripts.batch_runner status --state batch-state.json

docs/batch-runner.md describes the state file, the timeout rule and the systemd unit.
"""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAILED = "failed"


@dataclass
class OptionState:
    """Where one separation option stands for one song: pending, running, done or failed."""

    state: str = PENDING
    started: float | None = None  # when the current attempt was queued (wall-clock seconds)
    requeues: int = 0
    reason: str | None = None


@dataclass
class SongState:
    name: str
    path: str
    ref: str | None = None  # the song's source_ref in the catalog ("file:<sha256>")
    song_id: str | None = None
    options: dict[str, OptionState] = field(default_factory=dict)


class StateFile:
    """The runner's memory on disk. Saves replace the file whole, so a kill -9 leaves the last complete state."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, SongState]:
        if not self.path.exists():
            return {}
        songs = json.loads(self.path.read_text())["songs"]
        return {
            name: SongState(**{**song, "options": {o: OptionState(**v) for o, v in song["options"].items()}})
            for name, song in songs.items()
        }

    def save(self, state: dict[str, SongState]) -> None:
        document = json.dumps({"songs": {name: asdict(song) for name, song in state.items()}}, indent=1)
        handle, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.")
        with os.fdopen(handle, "w") as out:
            out.write(document)
            out.flush()
            os.fsync(out.fileno())
        Path(temporary).replace(self.path)

    @staticmethod
    def ensure(state: dict[str, SongState], songs: list[tuple[str, str]], options: tuple[str, ...]) -> None:
        """Make sure every listed (name, path) song has a record with every option, leaving progress alone."""
        for name, path in songs:
            song = state.setdefault(name, SongState(name=name, path=path))
            for option in options:
                song.options.setdefault(option, OptionState())
