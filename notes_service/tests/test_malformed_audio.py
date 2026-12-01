"""Hostile vocal files: malformed or truncated audio fails fast with an error and uploads nothing.

The files are synthesised (shared/utils/synth_clip.py) and then cut or replaced, so no recording is needed.
"""

import time
from pathlib import Path

import pytest

from melody_extractor import MelodyExtractor
from shared.utils.synth_clip import write_wav

BROKEN = {
    "junk": b"not audio at all, just text " * 20,
    "empty": b"",
    "header-only": b"RIFF\x24\x00\x00\x00WAVEfmt ",
}


class FakeMinio:
    """A MinioClient that serves one object and records what is uploaded."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.uploads: list[str] = []

    async def download_file(self, bucket_name: str, object_key: str, file_path: str) -> None:  # noqa: ARG002 (the real signature)
        Path(file_path).write_bytes(self.data)

    async def upload_file(self, bucket_name: str, object_key: str, file_path: str) -> None:  # noqa: ARG002 (the real signature)
        self.uploads.append(object_key)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", BROKEN)
async def test_malformed_vocals_fail_quickly_and_upload_nothing(kind: str) -> None:
    minio = FakeMinio(BROKEN[kind])
    extractor = MelodyExtractor(melody_bucket="melody", minio_client=minio)  # type: ignore[arg-type]  # a fake of the used part
    started = time.perf_counter()
    with pytest.raises(RuntimeError):
        await extractor.extract_melody("song", "minio://vocals/song_vocals.mp3")
    assert time.perf_counter() - started < 10
    assert minio.uploads == []


@pytest.mark.asyncio
async def test_vocals_cut_short_are_read_as_far_as_they_go(tmp_path: Path) -> None:
    whole = write_wav(tmp_path / "clip.wav").read_bytes()
    minio = FakeMinio(whole[: len(whole) // 3])
    extractor = MelodyExtractor(melody_bucket="melody", minio_client=minio)  # type: ignore[arg-type]  # a fake of the used part
    result = await extractor.extract_melody("song", "minio://vocals/song_vocals.mp3")
    assert isinstance(result["melody"], list)
    assert sorted(minio.uploads) == ["song.json", "song.mid"]
