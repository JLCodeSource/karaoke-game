#!/usr/bin/env python3
"""Process a song list through every separation option, one at a time, and resume after any stop.

    uv run python -m scripts.batch_runner run --list matches.tsv --state batch-state.json
    uv run python -m scripts.batch_runner status --state batch-state.json

docs/batch-runner.md describes the state file, the timeout rule and the systemd unit.
"""

import hashlib
import json
import logging
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

logger = logging.getLogger("batch_runner")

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
        options = tuple(dict.fromkeys(option for song in state.values() for option in song.options))
        self.path.with_suffix(".txt").write_text(render_status(state, options))

    @staticmethod
    def ensure(state: dict[str, SongState], songs: list[tuple[str, str]], options: tuple[str, ...]) -> None:
        """Make sure every listed (name, path) song has a record with every option, leaving progress alone."""
        for name, path in songs:
            song = state.setdefault(name, SongState(name=name, path=path))
            for option in options:
                song.options.setdefault(option, OptionState())


def render_status(state: dict[str, SongState], options: tuple[str, ...]) -> str:
    """Per option, how many songs are done, pending (waiting or running) and failed, then each failure's reason."""
    lines = [f"songs: {len(state)}", "option  done  pending  failed"]
    failures = []
    for option in options:
        states = [song.options.get(option, OptionState()) for song in state.values()]
        done = sum(o.state == DONE for o in states)
        failed = sum(o.state == FAILED for o in states)
        lines.append(f"{option:<6} {done:>5} {len(states) - done - failed:>8} {failed:>7}")
        failures += [
            f"  {s.name} [{option}]: {o.reason}" for s, o in zip(state.values(), states, strict=True) if o.state == FAILED
        ]
    return "\n".join(lines + (["", "failed:", *failures] if failures else [])) + "\n"


def retry_failed(state: dict[str, SongState]) -> int:
    """Put every failed option back to pending; how many there were."""
    count = 0
    for song in state.values():
        for option, current in song.options.items():
            if current.state == FAILED:
                song.options[option] = OptionState()
                count += 1
    return count


@dataclass(frozen=True)
class ListedSong:
    """A row of the song list: what to call it and where its audio file is."""

    name: str
    title: str
    artist: str
    path: str


@dataclass(frozen=True)
class SongStatus:
    status: str  # queued, processing, completed or failed
    error: str | None


TRANSIENT_CLIENT_ERRORS = (401, 403, 408, 429)  # a bad key or a busy server: fix it and run again


class ApiError(Exception):
    """The API refused a request. A 4xx will not change by asking again; a 5xx might."""

    def __init__(self, status_code: int, text: str) -> None:
        super().__init__(f"HTTP {status_code}: {text[:200]}")
        self.status_code = status_code

    @property
    def permanent(self) -> bool:
        """Asking again will not help: a rejected request, not a refused key, a busy server or one that is away."""
        return 400 <= self.status_code < 500 and self.status_code not in TRANSIENT_CLIENT_ERRORS


class Api:
    """The few calls of the game's HTTP API (docs/api.md) the runner makes."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def _check(self, response: httpx.Response) -> httpx.Response:
        if response.is_error:
            raise ApiError(response.status_code, response.text)
        return response

    def lookup(self, ref: str) -> str | None:
        """The id of the catalog song with this source_ref, or None."""
        rows = self._check(self.client.get("/api/v1/songs", params={"source_ref": ref})).json()
        return str(rows[0]["song_id"]) if rows else None

    def ingest(self, song: ListedSong, audio: Path, option: str, ref: str) -> str:
        """Upload the song, to be separated with ``option``; its id."""
        manifest = {"title": song.title, "artist": song.artist, "quality": option}
        with audio.open("rb") as upload:
            response = self.client.post(
                "/api/v1/songs",
                files={"manifest": ("manifest.json", json.dumps(manifest), "application/json"), "audio": (audio.name, upload)},
                data={"source_ref": ref},
                timeout=300,
            )
        return str(self._check(response).json()["song_id"])

    def reprocess(self, song_id: str, option: str) -> None:
        self._check(self.client.post(f"/api/v1/songs/{song_id}/reprocess", json={"quality": option}))

    def status(self, song_id: str) -> SongStatus:
        body = self._check(self.client.get(f"/songs/{song_id}/status")).json()
        return SongStatus(status=body["status"], error=body.get("error"))

    def stems(self, song_id: str) -> list[str]:
        """The separation options the song has stems for."""
        return [str(option) for option in self._check(self.client.get(f"/api/v1/songs/{song_id}/stems")).json()["options"]]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as audio:
        for block in iter(lambda: audio.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class Runner:
    """Takes each song through every option, one at a time, saving after every step."""

    def __init__(
        self,
        api: Api,
        state_file: StateFile,
        options: tuple[str, ...],
        *,
        timeout: float,
        poll: float,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api = api
        self.state_file = state_file
        self.options = options
        self.timeout = timeout
        self.poll = poll
        self.clock = clock
        self.sleep = sleep
        self.state = state_file.load()

    def run(self, songs: list[ListedSong], limit: int | None = None) -> int:
        """Work through the songs; how many were left unfinished by a server or network error (to run again)."""
        StateFile.ensure(self.state, [(s.name, s.path) for s in songs], self.options)
        self.state_file.save(self.state)
        worked = errors = 0
        for listed in songs:
            if limit is not None and worked >= limit:
                break
            song = self.state[listed.name]
            if all(song.options[o].state in (DONE, FAILED) for o in self.options):
                continue
            try:
                self.process(listed, song)
            except (ApiError, httpx.TransportError) as err:
                logger.warning("%s: %s; left for the next run", song.name, err)
                errors += 1
            worked += 1
        return errors

    def process(self, listed: ListedSong, song: SongState) -> None:
        audio = Path(listed.path)
        if not audio.exists():
            self.fail_all(song, f"audio file missing: {audio}")
            return
        song.ref = song.ref or "file:" + sha256(audio)
        for option in self.options:
            current = song.options[option]
            if current.state in (DONE, FAILED):
                continue
            try:
                self.begin(listed, audio, song, option)
                if current.state == RUNNING:
                    self.wait(song, option)
            except ApiError as err:
                if not err.permanent:
                    raise
                if song.song_id is None:  # the song itself is refused, so every option is
                    self.fail_all(song, str(err))
                    return
                current.state, current.reason = FAILED, str(err)
                self.save()

    def fail_all(self, song: SongState, reason: str) -> None:
        for option in self.options:
            if song.options[option].state not in (DONE, FAILED):
                song.options[option].state, song.options[option].reason = FAILED, reason
        self.save()

    def save(self) -> None:
        self.state_file.save(self.state)

    def start(self, current: OptionState) -> None:
        """Record that the option is being made now. A resumed option keeps the time its attempt began."""
        current.state = RUNNING
        current.started = current.started if current.started is not None else self.clock()
        self.save()

    def begin(self, listed: ListedSong, audio: Path, song: SongState, option: str) -> None:
        """Get the option queued (once, even across restarts), or see that it is already made or being made."""
        current = song.options[option]
        assert song.ref is not None
        song.song_id = song.song_id or self.api.lookup(song.ref)
        if song.song_id is None:
            self.start(current)
            song.song_id = self.api.ingest(listed, audio, option, song.ref)
            self.save()
            return
        status = self.api.status(song.song_id).status
        if status in ("queued", "processing"):
            self.start(current)  # this attempt, or one begun before a restart, is under way
        elif status == "completed" and option in self.api.stems(song.song_id):
            current.state = DONE
            self.save()
        else:
            self.start(current)
            self.api.reprocess(song.song_id, option)

    def wait(self, song: SongState, option: str) -> None:
        current = song.options[option]
        assert song.song_id is not None
        while current.state == RUNNING:
            try:
                status = self.api.status(song.song_id)
            except httpx.TransportError as err:
                logger.warning("%s: cannot poll (%s); trying again", song.name, err)
                self.sleep(self.poll)
                continue
            problem = self.problem_with(status, song.song_id, option, current)
            if status.status == "completed" and problem is None:
                current.state = DONE
            elif status.status == "failed":
                current.state, current.reason = FAILED, status.error or "processing failed"
            elif problem is not None and current.requeues == 0:
                logger.warning("%s [%s]: %s; queueing it again", song.name, option, problem[0])
                current.requeues, current.started = 1, self.clock()
                self.save()
                self.api.reprocess(song.song_id, option)
                continue
            elif problem is not None:
                current.state, current.reason = FAILED, problem[1]
            else:
                self.sleep(self.poll)
                continue
            self.save()

    def problem_with(self, status: SongStatus, song_id: str, option: str, current: OptionState) -> tuple[str, str] | None:
        """What is wrong with the attempt, as (the problem, the reason to record if it recurs), or None."""
        if status.status == "completed" and option not in self.api.stems(song_id):
            return (
                f"finished without the {option} stems",
                f"finished without the {option} stems, queued again once and again without them",
            )
        if status.status in ("queued", "processing") and self.clock() - (current.started or 0) > self.timeout:
            stuck = f"stuck in {status.status} for over {self.timeout:g}s"
            return stuck, f"{stuck}, queued again once and stuck again"
        return None
