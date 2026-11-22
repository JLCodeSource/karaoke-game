"""Align a stored song's lyrics to its vocal stem and keep the result beside the lyrics."""

import asyncio
import io
import subprocess
import wave

import numpy as np

from shared.schemas.lyric_alignment import AlignedLine, AlignedLyrics
from shared.schemas.song_package import LyricItem
from shared.utils.lyric_align import align_lines
from store import SongStore

RATE = 16000
DECODE_TIMEOUT = 120


class AlignError(RuntimeError):
    """The song cannot be aligned (no lyrics, no vocals, or a stem that cannot be decoded)."""


def _decode_wav(data: bytes) -> tuple[np.ndarray, int] | None:
    """16-bit PCM WAV as (mono float32 samples, rate), or None if it is not that."""
    try:
        with wave.open(io.BytesIO(data)) as f:
            if f.getsampwidth() != 2:
                return None
            pcm = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
            mono = pcm.reshape(-1, f.getnchannels()).mean(axis=1) if f.getnchannels() > 1 else pcm
            return mono, f.getframerate()
    except (wave.Error, EOFError, ValueError):
        return None


def decode_mono(data: bytes) -> tuple[np.ndarray, int]:
    """The stem as (mono float32 samples, rate): WAV directly, anything else (mp3, ...) via ffmpeg at 16 kHz."""
    if (wav := _decode_wav(data)) is not None:
        return wav
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, the audio goes through stdin
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(RATE), "pipe:1"],  # noqa: S607
            input=data,
            capture_output=True,
            check=True,
            timeout=DECODE_TIMEOUT,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as err:
        msg = "the vocal stem could not be decoded"
        raise AlignError(msg) from err
    return np.frombuffer(done.stdout, dtype="<f4"), RATE


def align(lyrics: list[LyricItem], vocals: bytes) -> AlignedLyrics:
    samples, rate = decode_mono(vocals)
    if not len(samples):
        msg = "the vocal stem is empty"
        raise AlignError(msg)
    result = align_lines([(item.text, item.start, item.duration) for item in lyrics], samples, rate)
    return AlignedLyrics(
        offset=result.offset,
        confidence=round(result.confidence, 3),
        lines=[
            AlignedLine(
                text=line.text,
                start=round(line.start, 3),
                duration=round(line.duration, 3),
                words=[LyricItem(text=w.text, start=round(w.start, 3), duration=round(w.duration, 3)) for w in line.words],
            )
            for line in result.lines
        ],
    )


async def align_song(store: SongStore, song_id: str) -> AlignedLyrics:
    """Align the song's lyrics to its vocal stem and store the result; the original lyrics stay as they are."""
    lyrics = await store.get_lyrics(song_id)
    if not lyrics:
        msg = "the song has no lyrics"
        raise AlignError(msg)
    if not await store.has_vocals(song_id):
        msg = "the song has no vocal stem yet"
        raise AlignError(msg)
    aligned = await asyncio.to_thread(align, lyrics, await store.get_vocals(song_id))
    await store.put_aligned_lyrics(song_id, aligned)
    return aligned
