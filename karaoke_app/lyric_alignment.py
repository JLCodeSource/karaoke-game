"""Align a stored song's lyrics to its vocal stem and keep the result beside the lyrics."""

import asyncio
import subprocess

import numpy as np

from shared.schemas.lyric_alignment import AlignedLine, AlignedLyrics
from shared.schemas.song_package import LyricItem
from shared.utils.lyric_align import align_lines
from store import SongStore

RATE = 16000
DECODE_TIMEOUT = 120


class AlignError(RuntimeError):
    """The song cannot be aligned (no lyrics, no vocals, or a stem that cannot be decoded)."""


def decode_mono(data: bytes, rate: int = RATE) -> np.ndarray:
    """Any audio file the stem may be (mp3, wav, ...) as mono float32 samples, via ffmpeg."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, the audio goes through stdin
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(rate), "pipe:1"],  # noqa: S607
            input=data,
            capture_output=True,
            check=True,
            timeout=DECODE_TIMEOUT,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as err:
        msg = "the vocal stem could not be decoded"
        raise AlignError(msg) from err
    return np.frombuffer(done.stdout, dtype="<f4")


def align(lyrics: list[LyricItem], vocals: bytes) -> AlignedLyrics:
    samples = decode_mono(vocals)
    if not len(samples):
        msg = "the vocal stem is empty"
        raise AlignError(msg)
    result = align_lines([(item.text, item.start, item.duration) for item in lyrics], samples, RATE)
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
