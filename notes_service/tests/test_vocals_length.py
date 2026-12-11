"""Vocals that cannot be read to their end fail the notes with the reason, and a damaged frame is skipped."""

import subprocess
from pathlib import Path

import pytest
from test_malformed_audio import FakeMinio, extractor_for

from shared.utils.audio_decode import AudioTruncatedError

SECONDS = 20


def vocals_mp3(directory: Path) -> bytes:
    """A synthesised MP3 of a steady tone (its header claims the whole length)."""
    path = directory / "vocals.mp3"
    subprocess.run(  # noqa: S603 - fixed arguments
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f=330:d={SECONDS}", "-b:a", "128k", str(path)],  # noqa: S607
        check=True,
    )
    return path.read_bytes()


@pytest.mark.asyncio
async def test_vocals_cut_off_part_way_fail_with_where_they_stop(tmp_path: Path) -> None:
    whole = vocals_mp3(tmp_path)
    minio = FakeMinio(whole[: len(whole) // 4])  # the header still claims all of it
    with pytest.raises(AudioTruncatedError, match=r"could not be read past 0:0\d: the file may be damaged"):
        await extractor_for(minio).extract_melody("song", "minio://vocals/song_vocals.mp3")
    assert minio.uploads == []


@pytest.mark.asyncio
async def test_vocals_with_a_damaged_frame_are_read_to_the_end(tmp_path: Path) -> None:
    data = bytearray(vocals_mp3(tmp_path))
    middle = len(data) // 2
    data[middle : middle + 400] = bytes(400)
    minio = FakeMinio(bytes(data))
    result = await extractor_for(minio).extract_melody("song", "minio://vocals/song_vocals.mp3")
    assert isinstance(result["melody"], list)
    assert sorted(minio.uploads) == ["song.json", "song.mid"]
