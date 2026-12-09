"""Tolerant decoding: an MP3 with a damaged frame in the middle still decodes to its full length."""

import subprocess
import wave
from pathlib import Path

import pytest

from shared.utils.audio_decode import (
    LENGTH_TOLERANCE_SECONDS,
    AudioTruncatedError,
    check_length,
    decode_to_wav,
    source_duration,
)
from shared.utils.synth_clip import write_damaged_mp3

SECONDS = 40


def damaged_mp3(directory: Path) -> Path:
    return write_damaged_mp3(directory / "clip.mp3", SECONDS)


def test_a_damaged_mp3_decodes_to_its_full_length(tmp_path: Path) -> None:
    mp3 = damaged_mp3(tmp_path)
    target = tmp_path / "decoded.wav"
    assert decode_to_wav(mp3, target)
    with wave.open(str(target)) as decoded:
        assert decoded.getnframes() / decoded.getframerate() == pytest.approx(SECONDS, abs=LENGTH_TOLERANCE_SECONDS)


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


class Raising:
    """A stand-in for subprocess.run that raises ``error``."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __call__(self, *_args: object, **_kwargs: object) -> object:
        raise self.error


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("ffmpeg", 1), FileNotFoundError("ffmpeg")])
def test_a_decoder_that_times_out_or_is_missing_is_no_decode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(subprocess, "run", Raising(error))
    assert not decode_to_wav(tmp_path / "in.mp3", tmp_path / "out.wav")


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("ffprobe", 1), FileNotFoundError("ffprobe")])
def test_a_probe_that_times_out_or_is_missing_knows_no_length(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(subprocess, "run", Raising(error))
    assert source_duration(tmp_path / "in.mp3") is None


def test_a_probe_that_prints_no_number_knows_no_length(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: subprocess.CompletedProcess([], 0, stdout="N/A\n"))
    assert source_duration(tmp_path / "in.mp3") is None
