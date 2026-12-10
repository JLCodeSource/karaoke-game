"""Align a stored song's lyrics to its vocal stem and keep the result beside the lyrics."""

import asyncio
import io
import subprocess
import wave

import numpy as np

from shared.schemas.lyric_alignment import AlignedLine, AlignedLyrics, WordTimedLyrics
from shared.schemas.song_package import LyricItem
from shared.utils.lyric_align import HOP, Alignment, activity, align_lines
from store import SongStore

RATE = 16000
DECODE_TIMEOUT = 120
CRUSHED_LINE = 0.1  # seconds: no sung line is this short, so one that is has been squeezed by the clamping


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


def _stem(data: bytes) -> tuple[np.ndarray, int]:
    """The decoded stem, refused when there is nothing in it."""
    samples, rate = decode_mono(data)
    if not len(samples):
        msg = "the vocal stem is empty"
        raise AlignError(msg)
    return samples, rate


def _retimed(words: list[LyricItem], old: tuple[float, float], new: tuple[float, float]) -> list[LyricItem]:
    """Words moved from the span ``old`` (start, duration) to ``new``, keeping where each sits inside the line."""
    scale = new[1] / old[1] if old[1] > 0 else 1.0
    return [
        LyricItem(
            text=w.text,
            start=round(max(0.0, new[0] + (w.start - old[0]) * scale), 3),
            duration=max(0.001, round(w.duration * scale, 3)),
        )
        for w in words
    ]


def _aligned(result: Alignment, known_words: WordTimedLyrics | None) -> AlignedLyrics:
    crushed = sum(line.duration < CRUSHED_LINE for line in result.lines)
    if crushed * 4 > len(result.lines):  # an odd overlapping line may be short; a quarter of the song may not
        msg = f"the aligner squeezed {crushed} of {len(result.lines)} lines to nothing, so the original times are kept"
        raise AlignError(msg)
    lines: list[AlignedLine] = []
    for i, line in enumerate(result.lines):
        words = [LyricItem(text=w.text, start=round(w.start, 3), duration=round(w.duration, 3)) for w in line.words]
        if known_words and known_words.lines[i].words:
            before = known_words.lines[i]
            words = _retimed(before.words, (before.start, before.duration), (line.start, line.duration))
        lines.append(AlignedLine(text=line.text, start=round(line.start, 3), duration=round(line.duration, 3), words=words))
    return AlignedLyrics(offset=result.offset, confidence=round(result.confidence, 3), lines=lines)


def align(lyrics: list[LyricItem], vocals: bytes, known_words: WordTimedLyrics | None = None) -> AlignedLyrics:
    """Align lines to the vocal stem. With LRCLIB's word timing, its lines are the starting point and its words keep
    their places inside each line (moved with it) instead of being spread by letter count."""
    samples, rate = _stem(vocals)
    start_lines = known_words.line_items() if known_words else lyrics
    result = align_lines([(item.text, item.start, item.duration) for item in start_lines], samples, rate)
    return _aligned(result, known_words)


async def align_song(store: SongStore, song_id: str) -> AlignedLyrics:
    """Align the song's lyrics to its vocal stem and store the result; the original lyrics stay as they are."""
    known_words = await store.get_word_lyrics(song_id)
    lyrics = await store.get_lyrics(song_id) or (known_words.line_items() if known_words else [])
    plain = [] if lyrics else await store.get_plain_lyrics(song_id)
    if not (lyrics or plain):
        msg = "the song has no lyrics"
        raise AlignError(msg)
    if not await store.has_vocals(song_id):
        msg = "the song has no vocal stem yet"
        raise AlignError(msg)
    vocals = await store.get_vocals(song_id)
    aligned = (
        await asyncio.to_thread(align_plain, plain, vocals)
        if plain
        else await asyncio.to_thread(align, lyrics, vocals, known_words)
    )
    await store.put_aligned_lyrics(song_id, aligned)
    return aligned


MIN_RUN = 0.3  # seconds: shorter bursts of activity are noise, not singing


def _singing_span(samples: np.ndarray, rate: int) -> tuple[float, float]:
    """Where the first and the last real stretch of singing start and end (the whole stem if there is none)."""
    edges = np.diff(np.concatenate([[0], (activity(samples, rate) > 0).astype(int), [0]]))
    runs = [
        (a, b) for a, b in zip(np.flatnonzero(edges > 0), np.flatnonzero(edges < 0), strict=True) if (b - a) * HOP >= MIN_RUN
    ]
    return (runs[0][0] * HOP, runs[-1][1] * HOP) if runs else (0.0, len(samples) / rate)


def _rough_times(lines: list[str], samples: np.ndarray, rate: int) -> list[tuple[str, float, float]]:
    """Starting times for untimed lines: the stretch where the voice sings, shared out by each line's letter count."""
    first, last = _singing_span(samples, rate)
    weights = [max(1, len(line.replace(" ", ""))) for line in lines]
    at, rough = first, []
    for line, weight in zip(lines, weights, strict=True):
        span = (last - first) * weight / sum(weights)
        rough.append((line, at, span))
        at += span
    return rough


def align_plain(lines: list[str], vocals: bytes) -> AlignedLyrics:
    """Time untimed lyrics (one string per line) against the vocal stem: spread over the singing, then fitted as
    ordinary lyric lines are."""
    samples, rate = _stem(vocals)
    return _aligned(align_lines(_rough_times(lines, samples, rate), samples, rate), None)
