"""
Turn frame-level f0 + voicing confidence (e.g. SwiftF0) into discrete notes.

Pure numpy; no model or audio dependency, so it is cheap to unit test.

Pipeline (all parameters live in :class:`SegmenterParams`):

1. **Voicing**: a frame is voiced when ``confidence >= confidence_threshold`` and ``f0 > 0``.
   SwiftF0 calibrates its confidence so that 0.5 is the voiced decision point.
2. **Gap bridging**: unvoiced gaps of at most ``max_gap_s`` between voiced frames are bridged, so a
   one-frame confidence dropout in the middle of a held note does not cut it in two.
3. **Cents domain + median smoothing**: f0 is converted to fractional MIDI note numbers and median
   filtered over ``median_frames`` frames *within each voiced run*. This removes octave blips and
   single-frame outliers without smearing note edges the way a mean would.
4. **Split on pitch change**: walking a voiced run, a note keeps a reference pitch (the median of
   its frames so far). A new note starts when ``split_frames`` consecutive frames sit more than
   ``split_semitones`` away from that reference. Hysteresis in both pitch and time is what lets
   vibrato (typically +/-0.5 st at 5-7 Hz) stay inside one note while a real step to the next
   note splits.
5. **Minimum duration**: notes shorter than ``min_note_s`` are dropped. This is also how glides are
   handled: a slow slide between two notes produces a few short staircase fragments, which are
   removed, leaving the stable notes at either end.
6. **Merge**: neighbouring notes that round to the same MIDI number and are at most ``max_gap_s``
   apart are joined (undoing splits caused by drift within one sung note).
7. **Pitch**: a note's MIDI number is ``round(median of its frames)``.

Defaults suit sung vocals at SwiftF0's 16 ms hop.
"""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True)
class SegmenterParams:
    """Tunable segmentation parameters (defaults tuned for vocals at a 16 ms hop)."""

    confidence_threshold: float = 0.5  # voiced if confidence >= this (SwiftF0 default)
    median_frames: int = 5  # odd; median filter width, ~80 ms at 16 ms hop
    split_semitones: float = 0.8  # deviation from the note's reference that counts as a pitch change
    split_frames: int = 4  # ...and must persist this many consecutive frames (~64 ms)
    min_note_s: float = 0.08  # drop notes shorter than this
    max_gap_s: float = 0.06  # bridge unvoiced gaps / merge same-pitch neighbours within this
    fmin_hz: float = 46.875  # ignore f0 outside SwiftF0's range
    fmax_hz: float = 2093.75


@dataclass(frozen=True)
class Note:
    """A segmented note. ``pitch`` is a MIDI note number; times are seconds."""

    pitch: int
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def hz_to_midi(hz: npt.ArrayLike) -> npt.NDArray[np.float64]:
    """Convert frequency in Hz to fractional MIDI note numbers (A4 = 440 Hz = 69)."""
    return 69.0 + 12.0 * np.log2(np.asarray(hz, dtype=np.float64) / 440.0)


def _median_filter(values: npt.NDArray[np.float64], width: int) -> npt.NDArray[np.float64]:
    if width <= 1 or len(values) < 2:
        return values
    pad = width // 2
    padded = np.pad(values, pad, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, width)
    return np.median(windows, axis=1)


def _runs(mask: npt.NDArray[np.bool_]) -> list[tuple[int, int]]:
    """Return [start, end) index pairs of consecutive True values."""
    if not mask.any():
        return []
    edges = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(edges == 1).tolist(), np.flatnonzero(edges == -1).tolist(), strict=True))


def _split_run(pitch: npt.NDArray[np.float64], params: SegmenterParams) -> list[tuple[int, int]]:
    """Split one smoothed voiced run into [start, end) index segments of stable pitch."""
    segments: list[tuple[int, int]] = []
    start = 0
    i = 0
    n = len(pitch)
    while i < n:
        reference = float(np.median(pitch[start : i + 1])) if i > start else float(pitch[start])
        deviates = np.abs(pitch[i : i + params.split_frames] - reference) > params.split_semitones
        if len(deviates) == params.split_frames and deviates.all():
            segments.append((start, i))
            start = i
            i += params.split_frames
            continue
        i += 1
    segments.append((start, n))
    return segments


def segment_notes(
    timestamps: npt.ArrayLike,
    f0_hz: npt.ArrayLike,
    confidence: npt.ArrayLike,
    params: SegmenterParams | None = None,
) -> list[Note]:
    """
    Segment frame-level pitch into notes.

    Args:
        timestamps: Frame times in seconds (uniform hop).
        f0_hz: Estimated f0 per frame in Hz.
        confidence: Voicing confidence per frame in [0, 1].
        params: Segmentation parameters; defaults to :class:`SegmenterParams`.

    Returns:
        Notes sorted by start time.
    """
    p = params or SegmenterParams()
    t = np.asarray(timestamps, dtype=np.float64)
    f0 = np.asarray(f0_hz, dtype=np.float64)
    conf = np.asarray(confidence, dtype=np.float64)
    if not (len(t) == len(f0) == len(conf)):
        msg = "timestamps, f0_hz and confidence must have the same length"
        raise ValueError(msg)
    if len(t) < 2:
        return []

    hop = float(np.median(np.diff(t)))
    voiced = (conf >= p.confidence_threshold) & np.isfinite(f0) & (f0 >= p.fmin_hz) & (f0 <= p.fmax_hz)
    midi = np.full(len(t), np.nan)
    midi[voiced] = hz_to_midi(f0[voiced])

    # Bridge short unvoiced gaps so one-frame dropouts do not split a note. Bridged frames are filled
    # by nearest-neighbour hold of the pitch before the gap.
    max_gap = max(1, round(p.max_gap_s / hop))
    for gap_start, gap_end in _runs(~voiced):
        if gap_start > 0 and gap_end < len(t) and gap_end - gap_start <= max_gap:
            midi[gap_start:gap_end] = midi[gap_start - 1]
    present = ~np.isnan(midi)

    min_frames = max(1, round(p.min_note_s / hop))
    candidates: list[Note] = []
    for run_start, run_end in _runs(present):
        smooth = _median_filter(midi[run_start:run_end], p.median_frames)
        for seg_start, seg_end in _split_run(smooth, p):
            if seg_end - seg_start < min_frames:
                continue
            first, last = run_start + seg_start, run_start + seg_end - 1
            pitch = round(float(np.median(smooth[seg_start:seg_end])))
            candidates.append(Note(pitch, max(0.0, float(t[first]) - hop / 2), float(t[last]) + hop / 2))

    # Merge same-pitch neighbours that are touching (or nearly), e.g. split by drift.
    notes: list[Note] = []
    for note in candidates:
        if notes and notes[-1].pitch == note.pitch and note.start - notes[-1].end <= p.max_gap_s:
            notes[-1] = Note(note.pitch, notes[-1].start, note.end)
        else:
            notes.append(note)
    return notes
