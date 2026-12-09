"""Tolerant audio decoding (ffmpeg skips frames it cannot read) and the length check that catches a short result."""

import subprocess
from pathlib import Path

LENGTH_TOLERANCE_SECONDS = 3.0  # how much shorter than its source a decoded or separated file may be
DECODE_TIMEOUT_SECONDS = 600
PROBE_TIMEOUT_SECONDS = 30
SECONDS_PER_MINUTE = 60


class AudioTruncatedError(Exception):
    """Raised when audio comes out shorter than its source: the decoder gave up part-way."""


def decode_to_wav(source: str | Path, target: str | Path) -> bool:
    """Decode ``source`` to a WAV at ``target``, skipping frames that cannot be read. False if ffmpeg cannot decode it."""
    try:
        subprocess.run(  # noqa: S603 - fixed argument list
            ["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vn", "-map", "0:a:0", str(target)],  # noqa: S607
            capture_output=True,
            check=True,
            timeout=DECODE_TIMEOUT_SECONDS,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        return False
    return Path(target).exists()


def source_duration(path: str | Path) -> float | None:
    """The length ``path`` claims in its container, in seconds, or None if it cannot be probed."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=PROBE_TIMEOUT_SECONDS,
        )
        return float(done.stdout.strip())
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, ValueError):
        return None


def check_length(source_seconds: float | None, result_seconds: float, what: str) -> None:
    """Raise AudioTruncatedError if ``result_seconds`` is more than the tolerance short of ``source_seconds``."""
    if source_seconds is None or result_seconds >= source_seconds - LENGTH_TOLERANCE_SECONDS:
        return
    minutes, seconds = divmod(int(result_seconds), SECONDS_PER_MINUTE)
    msg = f"The {what} could not be read past {minutes}:{seconds:02d}: the file may be damaged"
    raise AudioTruncatedError(msg)
