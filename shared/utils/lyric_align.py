"""Align lyric lines (and their words) to a vocal stem, using nothing but numpy.

Why not a neural forced aligner: wav2vec2/MMS CTC aligners (torchaudio, BSD) and Whisper-based ones need hundreds of
MB of model and torch on every machine that serves the API, and word-level CTC on sung, stretched vowels is shaky.
Here the lyrics already carry rough times, so what is wrong is usually *where* they sit, not what is sung. A voice
activity envelope of the separated vocal stem is enough to fix that: find the shift that best matches the lines to
the singing, refine each line on its own, snap its edges to the nearest vocal onset/offset, and spread its words over
the sung part by letter count. See ``docs/lyric-alignment.md`` for the survey and the benchmark.
"""

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

HOP = 0.01  # seconds per envelope frame
MAX_SHIFT = 30.0  # seconds, the same range as the per-song lyric offset
LINE_WINDOW = 2.0  # how far a single line may move from the global fit
SNAP = 0.6  # how far an edge may move to meet a vocal onset or offset
MIN_SILENCE = 0.25  # gaps shorter than this inside a line are bridged
MARGIN = 0.3  # seconds of silence expected before and after a line


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    duration: float


@dataclass(frozen=True)
class AlignedLine:
    text: str
    start: float
    duration: float
    words: tuple[Word, ...]


@dataclass(frozen=True)
class Alignment:
    offset: float  # the global shift that was found (seconds, positive: the lyrics were early)
    lines: tuple[AlignedLine, ...]
    confidence: float  # share of the vocal activity that falls inside a line, 0..1


def activity(samples: np.ndarray, rate: int) -> np.ndarray:
    """Per-frame vocal activity in [0, 1]: smoothed RMS level against the stem's own noise floor and peak."""
    step = max(1, round(rate * HOP))
    frames = len(samples) // step
    if frames == 0:
        return np.zeros(0)
    blocks = samples[: frames * step].astype(np.float64).reshape(frames, step)
    db = 20 * np.log10(np.sqrt((blocks**2).mean(axis=1)) + 1e-9)
    db = np.convolve(db, np.ones(5) / 5, mode="same")
    floor, peak = np.percentile(db, 10), np.percentile(db, 98)
    if peak - floor < 6:  # nothing but noise or a constant tone: no singing to align to
        return np.zeros(frames)
    return np.asarray((db > floor + 0.35 * (peak - floor)).astype(np.float64))


def _bridge(mask: np.ndarray, gap: float) -> np.ndarray:
    """Fill silences shorter than ``gap`` seconds so one sung phrase is one run."""
    out = mask.copy()
    limit = round(gap / HOP)
    idx = np.flatnonzero(mask > 0)
    for a, b in pairwise(idx.tolist()):
        if 1 < b - a <= limit:
            out[a:b] = 1.0
    return out


def global_offset(lines: list[tuple[float, float]], act: np.ndarray) -> float:
    """The shift (seconds) that, added to every line, makes the lines cover the singing best."""
    if not lines or not act.any():
        return 0.0
    size = len(act)
    mask = np.zeros(size)
    for start, end in lines:
        mask[max(0, round(start / HOP)) : min(size, round(end / HOP))] = 1.0
    span = round(MAX_SHIFT / HOP)
    fft_len = 1 << (2 * size).bit_length()
    corr = np.fft.irfft(np.fft.rfft(act - act.mean(), fft_len) * np.conj(np.fft.rfft(mask - mask.mean(), fft_len)), fft_len)
    lags = np.arange(-span, span + 1)
    best = int(lags[np.argmax(corr[lags % fft_len])])  # the lag at which act best matches the mask
    return best * HOP


def _line_score(act: np.ndarray, start: int, end: int, margin: int) -> float:
    inside = act[max(0, start) : max(0, end)]
    around = np.concatenate([act[max(0, start - margin) : max(0, start)], act[max(0, end) : max(0, end) + margin]])
    if not len(inside):
        return -1.0
    return float(inside.mean() - (0.6 * around.mean() if len(around) else 0.0))


def _runs(act: np.ndarray) -> list[tuple[int, int]]:
    edges = np.diff(np.concatenate([[0.0], act, [0.0]]))
    return list(zip(np.flatnonzero(edges > 0).tolist(), np.flatnonzero(edges < 0).tolist(), strict=True))


def _spread(text: str, start: float, end: float) -> tuple[Word, ...]:
    """Words over [start, end], each taking time in proportion to its letters."""
    parts = text.split()
    if not parts:
        return ()
    weights = np.array([max(1, len(part)) for part in parts], dtype=float)
    bounds = start + (end - start) * np.concatenate([[0.0], np.cumsum(weights) / weights.sum()])
    return tuple(Word(part, float(bounds[i]), float(bounds[i + 1] - bounds[i])) for i, part in enumerate(parts))


def align_lines(lines: list[tuple[str, float, float]], samples: np.ndarray, rate: int) -> Alignment:
    """Align ``(text, start, duration)`` lines to the vocal stem. Lines come back in order and never overlap."""
    act = _bridge(activity(samples, rate), MIN_SILENCE)
    spans = [(start, start + duration) for _, start, duration in lines]
    shift = global_offset(spans, act)
    runs = _runs(act)
    margin, window, snap = round(MARGIN / HOP), round(LINE_WINDOW / HOP), round(SNAP / HOP)
    out: list[AlignedLine] = []
    floor = 0  # frame where the previous line ended
    for text, start, duration in lines:
        s0, length = round((start + shift) / HOP), max(1, round(duration / HOP))
        candidates = range(-window, window + 1, 2)
        best = max(candidates, key=lambda d: _line_score(act, s0 + d, s0 + d + length, margin) - 0.02 * abs(d) * HOP)
        s, e = max(floor, s0 + best), s0 + best + length
        if act.any():  # snap the edges to the singing that is closest to them
            starts = [a for a, _ in runs if abs(a - s) <= snap and a >= floor]
            ends = [b for _, b in runs if abs(b - e) <= snap and b > s]
            s = min(starts, key=lambda a: abs(a - s)) if starts else s
            e = min(ends, key=lambda b: abs(b - e)) if ends else e
        e = max(e, s + 1)
        floor = e
        out.append(AlignedLine(text, s * HOP, (e - s) * HOP, _spread(text, s * HOP, e * HOP)))
    sung = float(act.sum())
    inside = sum(float(act[round(line.start / HOP) : round((line.start + line.duration) / HOP)].sum()) for line in out)
    return Alignment(round(shift, 3), tuple(out), min(1.0, inside / sung) if sung else 0.0)
