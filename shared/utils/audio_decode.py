"""Tolerant audio decoding (ffmpeg skips frames it cannot read) and the length check that catches a short result."""

from pathlib import Path

LENGTH_TOLERANCE_SECONDS = 3.0  # how much shorter than its source a decoded or separated file may be


class AudioTruncatedError(Exception):
    """Raised when audio comes out shorter than its source: the decoder gave up part-way."""


def decode_to_wav(source: str | Path, target: str | Path) -> bool:
    """Decode ``source`` to a WAV at ``target``, skipping frames that cannot be read. False if ffmpeg cannot decode it."""
    raise NotImplementedError


def source_duration(path: str | Path) -> float | None:
    """The length ``path`` claims in its container, in seconds, or None if it cannot be probed."""
    raise NotImplementedError


def check_length(source_seconds: float | None, result_seconds: float, what: str) -> None:
    """Raise AudioTruncatedError if ``result_seconds`` is more than the tolerance short of ``source_seconds``."""
    raise NotImplementedError
