"""Shared setup of the batch runner's tests: a clock that moves when the runner sleeps, a runner on the fake API,
and fixture songs with their own synthesised audio."""

import hashlib
from pathlib import Path

import httpx
from mutagen.id3 import APIC, Encoding
from mutagen.wave import WAVE

from scripts.batch_runner import Api, ListedSong, Runner, StateFile
from shared.utils.synth_clip import render_clip, write_wav
from tests.fake_karaoke_api import API_KEY, FakeKaraokeApi

OPTIONS = ("fast", "high")
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)  # a 1x1 image


class Clock:
    """Wall-clock time that only moves when the runner sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps = 0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.sleeps += 1
        assert self.sleeps < 1000, "the runner never gave up waiting"


def make_api(fake: FakeKaraokeApi) -> Api:
    return Api(httpx.Client(base_url="http://fake", transport=fake.transport(), headers={"X-API-Key": API_KEY}))


def make_runner(
    fake: FakeKaraokeApi,
    tmp_path: Path,
    clock: Clock | None = None,
    timeout: float = 600,
    options: tuple[str, ...] = OPTIONS,
) -> Runner:
    clock = clock or Clock()
    return Runner(
        make_api(fake),
        StateFile(tmp_path / "state.json"),
        options,
        timeout=timeout,
        poll=10,
        clock=clock.time,
        sleep=clock.sleep,
    )


def listed(
    tmp_path: Path, title: str = "Open Strings", artist: str = "Test Ensemble", *, art: bytes | None = None
) -> ListedSong:
    pitches = tuple(40 + sum(map(ord, title)) % 20 + step for step in range(3))  # each title gets its own clip
    audio = write_wav(tmp_path / f"{title}.wav", render_clip(pitches))
    if art:  # the cover is in the file's own tags
        tags = WAVE(audio)
        tags.add_tags()
        assert tags.tags is not None
        tags.tags.add(APIC(encoding=Encoding.UTF8, mime="image/png", type=3, desc="cover", data=art))
        tags.save()
    return ListedSong(name=f"{artist} - {title}", title=title, artist=artist, path=str(audio))


def ref_of(song: ListedSong) -> str:
    return "file:" + hashlib.sha256(Path(song.path).read_bytes()).hexdigest()
