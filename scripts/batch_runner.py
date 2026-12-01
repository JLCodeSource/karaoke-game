#!/usr/bin/env python3
"""Process a song list through every separation option, one at a time, and resume after any stop.

    uv run python -m scripts.batch_runner run --list matches.tsv --state batch-state.json
    uv run python -m scripts.batch_runner status --state batch-state.json

docs/batch-runner.md describes the state file, the timeout rule and the systemd unit.
"""

import argparse
import csv
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import IO

import httpx

from scripts.cover_art import find_art
from shared.separation_options import get_option, option_names

logger = logging.getLogger("batch_runner")

ACCEPTED_AUDIO = {".mp3", ".flac", ".wav", ".m4a", ".ogg"}  # what POST /api/v1/songs takes; anything else is converted
DEFAULT_BASE_URL = "http://localhost:8000"
DEFAULT_TIMEOUT = 45 * 60  # seconds one option may take before the song is queued again
DEFAULT_ACTIVE = "high"  # the option a song is left on when it had no active one before the batch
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
    previous_active: str | None = None  # the song's active option before the batch touched it
    activated: bool = False  # the song has been put on its wanted active option (or there was nothing to do)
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
class StemOptions:
    active: str | None
    options: list[str]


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

    def ingest(
        self,
        song: ListedSong,
        audio: Path,
        option: str,
        ref: str,
        duration: float | None = None,
        cover: tuple[bytes, str] | None = None,
    ) -> str:
        """Upload the song, with its cover (bytes and media type) when it has one, to be separated with ``option``; its id."""
        manifest: dict[str, object] = {"title": song.title, "artist": song.artist, "quality": option}
        if duration:
            manifest["duration"] = duration
        with audio.open("rb") as upload:
            parts: list[tuple[str, tuple[str, IO[bytes] | bytes | str, str | None]]] = [
                ("manifest", ("manifest.json", json.dumps(manifest), "application/json")),
                ("audio", (audio.name, upload, None)),
            ]
            if cover:
                parts.append(("cover", ("cover", cover[0], cover[1])))
            response = self.client.post(
                "/api/v1/songs",
                files=parts,
                data={"source_ref": ref},
                timeout=300,
            )
        return str(self._check(response).json()["song_id"])

    def reprocess(self, song_id: str, option: str) -> None:
        self._check(self.client.post(f"/api/v1/songs/{song_id}/reprocess", json={"quality": option}))

    def status(self, song_id: str) -> SongStatus:
        body = self._check(self.client.get(f"/songs/{song_id}/status")).json()
        return SongStatus(status=body["status"], error=body.get("error"))

    def stem_options(self, song_id: str) -> StemOptions:
        """The separation options the song has stems for, and the one that is active."""
        body = self._check(self.client.get(f"/api/v1/songs/{song_id}/stems")).json()
        return StemOptions(active=body.get("active"), options=[str(option) for option in body["options"]])

    def stems(self, song_id: str) -> list[str]:
        """The separation options the song has stems for."""
        return self.stem_options(song_id).options

    def activate(self, song_id: str, option: str) -> None:
        """Make ``option`` the one played; the server makes the notes again from its vocals."""
        self._check(self.client.put(f"/api/v1/songs/{song_id}/stems/active", json={"option": option}))


class ConfigError(Exception):
    """Something the user must fix before the runner can work: the list, the key, an option."""


class ConversionError(Exception):
    """ffmpeg could not turn the audio into a format the API takes."""


def probe_duration(path: Path) -> float | None:
    """The audio's length in seconds, or None when ffprobe is not there or cannot tell."""
    try:
        shown = subprocess.run(  # noqa: S603 (fixed command, the path is an argument)
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        ).stdout.strip()
        return round(float(shown), 1)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


@contextmanager
def prepared_audio(path: Path) -> Iterator[Path]:
    """The audio as the API takes it: the file itself, or a flac copy (removed afterwards) of any other format."""
    if path.suffix.lower() in ACCEPTED_AUDIO:
        yield path
        return
    folder = Path(tempfile.mkdtemp(prefix="karaoke-batch-"))
    try:
        converted = folder / "audio.flac"
        try:
            subprocess.run(  # noqa: S603 (fixed command, the path is an argument)
                ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vn", str(converted)],  # noqa: S607
                check=True,
                timeout=600,
            )
        except (OSError, subprocess.SubprocessError) as err:
            msg = f"could not convert {path.name} to flac: {err}"
            raise ConversionError(msg) from err
        yield converted
    finally:
        shutil.rmtree(folder, ignore_errors=True)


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
        activate: str | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api = api
        self.state_file = state_file
        self.options = options
        self.timeout = timeout
        self.poll = poll
        self.activate = activate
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
            if self.finished(song):
                continue
            try:
                self.process(listed, song)
            except (ApiError, httpx.TransportError) as err:
                logger.warning("%s: %s; left for the next run", song.name, err)
                errors += 1
            worked += 1
        return errors

    def finished(self, song: SongState) -> bool:
        """Every option is settled, and the song has been put on its wanted active option if any option was made."""
        settled = all(song.options[o].state in (DONE, FAILED) for o in self.options)
        return settled and (song.activated or not any(song.options[o].state == DONE for o in self.options))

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
            except ConversionError as err:
                self.fail_all(song, str(err))
                return
            except ApiError as err:
                if not err.permanent:
                    raise
                if song.song_id is None:  # the song itself is refused, so every option is
                    self.fail_all(song, str(err))
                    return
                current.state, current.reason = FAILED, str(err)
                self.save()
        self.activate_wanted(song)

    def activate_wanted(self, song: SongState) -> None:
        """Last step for a song: make its wanted option active (the server then makes the notes again, once)."""
        assert song.song_id is not None
        wanted = self.activate or song.previous_active or DEFAULT_ACTIVE
        stems = self.api.stem_options(song.song_id)
        if wanted not in stems.options:
            logger.warning("%s: no %s stems, so %s stays active", song.name, wanted, stems.active)
        elif stems.active != wanted:
            try:
                self.api.activate(song.song_id, wanted)
            except ApiError as err:
                if not err.permanent:
                    raise
                logger.warning("%s: could not make %s active: %s", song.name, wanted, err)
        song.activated = True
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
        if song.song_id is not None and song.previous_active is None and self.untouched(song):
            song.previous_active = self.api.stem_options(song.song_id).active  # before the first reprocess moves it
            self.save()
        if song.song_id is None:
            self.start(current)
            with prepared_audio(audio) as upload:
                song.song_id = self.api.ingest(listed, upload, option, song.ref, probe_duration(upload), find_art(audio))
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

    @staticmethod
    def untouched(song: SongState) -> bool:
        """No option has been queued yet by the runner."""
        return all(current.state == PENDING for current in song.options.values())

    def wait(self, song: SongState, option: str) -> None:
        """Poll until the option is done or failed, queueing it again (once) when it is stuck."""
        while song.options[option].state == RUNNING:
            status = self.poll_status(song)
            if status is None or not self.settle(song, option, status):
                self.sleep(self.poll)

    def poll_status(self, song: SongState) -> SongStatus | None:
        assert song.song_id is not None
        try:
            return self.api.status(song.song_id)
        except httpx.TransportError as err:
            logger.warning("%s: cannot poll (%s); trying again", song.name, err)
            return None

    def settle(self, song: SongState, option: str, status: SongStatus) -> bool:
        """Act on a status: finish, fail or queue the option again. False when there is nothing to do yet."""
        assert song.song_id is not None
        current = song.options[option]
        problem = self.problem_with(status, song.song_id, option, current)
        if status.status == "completed" and problem is None:
            current.state = DONE
        elif status.status == "failed":
            current.state, current.reason = FAILED, status.error or "processing failed"
        elif problem is None:
            return False
        elif current.requeues == 0:
            logger.warning("%s [%s]: %s; queueing it again", song.name, option, problem[0])
            current.requeues, current.started = 1, self.clock()
            self.save()
            self.api.reprocess(song.song_id, option)
            return True
        else:
            current.state, current.reason = FAILED, problem[1]
        self.save()
        return True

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


def read_list(path: Path, confidence: str | None = None) -> list[ListedSong]:
    """The songs of a tab-separated list with artist, title and matched_path columns (and optionally confidence)."""
    with path.open(newline="") as rows:
        reader = csv.DictReader(rows, delimiter="\t")
        missing = {"artist", "title", "matched_path"} - set(reader.fieldnames or ())
        if missing:
            msg = f"{path} has no {', '.join(sorted(missing))} column"
            raise ConfigError(msg)
        return [
            ListedSong(f"{row['artist']} - {row['title']}", row["title"], row["artist"], row["matched_path"])
            for row in reader
            if confidence is None or row.get("confidence") == confidence
        ]


def read_api_key(env: Mapping[str, str], env_file: Path) -> str:
    """KARAOKE_API_KEY from the environment, else from the env file (the game's .env)."""
    if env.get("KARAOKE_API_KEY"):
        return env["KARAOKE_API_KEY"]
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("KARAOKE_API_KEY="):
                return line.split("=", 1)[1].strip().strip("'\"")
    msg = f"no KARAOKE_API_KEY in the environment or in {env_file}"
    raise ConfigError(msg)


def single_option(text: str) -> str:
    """One separation option, known to shared/separation_options.py."""
    try:
        get_option(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(str(err)) from err
    return text


def option_list(text: str) -> tuple[str, ...]:
    """A comma-separated list of separation options, each known to shared/separation_options.py."""
    return tuple(single_option(name.strip()) for name in text.split(",") if name.strip())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="batch_runner", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("run", "ingest each listed song and make every option, resuming where the state file left off"),
        ("status", "print done, pending and failed per option"),
        ("retry", "put failed options back to pending"),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("--state", type=Path, default=Path("batch-state.json"), help="the state file")
        command.add_argument("--options", type=option_list, default=option_names(), help="comma-separated; default all")
        if name != "retry":
            command.add_argument("--list", type=Path, required=name == "run", help="tab-separated song list")
            command.add_argument("--confidence", help="only rows whose confidence column has this value")
        if name == "run":
            command.add_argument("--base-url", default=DEFAULT_BASE_URL)
            command.add_argument("--env-file", type=Path, default=Path(".env"), help="where KARAOKE_API_KEY may be")
            command.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds before a re-queue")
            command.add_argument("--poll", type=float, default=10, help="seconds between status checks")
            command.add_argument(
                "--activate",
                type=single_option,
                metavar="OPTION",
                help="the option each song is left on; default: its active option before the batch, else high",
            )
            command.add_argument("--limit", type=int, help="stop after this many songs")
    return parser


def main(
    argv: list[str] | None = None, *, env: Mapping[str, str] | None = None, transport: httpx.BaseTransport | None = None
) -> int:
    args = build_parser().parse_args(argv)
    state_file = StateFile(args.state)
    if args.command == "retry":
        state = state_file.load()
        count = retry_failed(state)
        state_file.save(state)
        sys.stdout.write(f"{count} failed option{'' if count == 1 else 's'} back to pending\n")
        return 0
    songs = read_list(args.list, args.confidence) if args.list else []
    if args.command == "status":
        state = state_file.load()
        StateFile.ensure(state, [(song.name, song.path) for song in songs], args.options)
        sys.stdout.write(render_status(state, args.options))
        return 0
    try:
        key = read_api_key(os.environ if env is None else env, args.env_file)
    except ConfigError as err:
        sys.stderr.write(f"batch_runner: {err}\n")
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with httpx.Client(base_url=args.base_url, headers={"X-API-Key": key}, transport=transport, timeout=30) as client:
        runner = Runner(Api(client), state_file, args.options, timeout=args.timeout, poll=args.poll, activate=args.activate)
        return 1 if runner.run(songs, args.limit) else 0


if __name__ == "__main__":  # pragma: no cover (tests/test_batch_kill.py runs it in a process)
    sys.exit(main())
