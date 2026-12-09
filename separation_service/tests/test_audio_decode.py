"""Tolerant decoding: an MP3 with a damaged frame in the middle still decodes to its full length."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile

from shared.utils.audio_decode import (
    LENGTH_TOLERANCE_SECONDS,
    AudioTruncatedError,
    check_length,
    decode_to_wav,
    source_duration,
)
from shared.utils.synth_clip import SAMPLE_RATE, write_wav

SECONDS = 40


def damaged_mp3(directory: Path) -> Path:
    """A synthesised MP3 whose middle holds a run of garbage bytes (frames the decoder cannot read)."""
    wav = write_wav(directory / "clip.wav", np.tile(np.sin(np.linspace(0, 2000, SAMPLE_RATE)).astype("float32"), SECONDS))
    mp3 = directory / "clip.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-b:a", "128k", str(mp3)], check=True)  # noqa: S603, S607
    data = bytearray(mp3.read_bytes())
    middle = len(data) // 2
    data[middle : middle + 600] = bytes(range(256)) * 2 + bytes(88)
    mp3.write_bytes(bytes(data))
    return mp3


def test_a_damaged_mp3_decodes_to_its_full_length(tmp_path: Path) -> None:
    mp3 = damaged_mp3(tmp_path)
    target = tmp_path / "decoded.wav"
    assert decode_to_wav(mp3, target)
    assert soundfile.info(target).duration == pytest.approx(SECONDS, abs=LENGTH_TOLERANCE_SECONDS)


def test_something_that_is_not_audio_does_not_decode(tmp_path: Path) -> None:
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"not audio at all " * 50)
    assert not decode_to_wav(junk, tmp_path / "decoded.wav")
    assert source_duration(junk) is None


def test_the_source_duration_is_read_from_the_container(tmp_path: Path) -> None:
    assert source_duration(damaged_mp3(tmp_path)) == pytest.approx(SECONDS, abs=1.0)


def test_a_short_result_fails_with_where_the_audio_stopped() -> None:
    with pytest.raises(AudioTruncatedError, match=r"could not be read past 0:07: the file may be damaged"):
        check_length(281.0, 7.4, "audio")


def test_a_result_within_the_tolerance_passes() -> None:
    check_length(281.0, 281.0 - LENGTH_TOLERANCE_SECONDS + 0.5, "audio")


def test_an_unknown_source_length_checks_nothing() -> None:
    check_length(None, 1.0, "audio")
