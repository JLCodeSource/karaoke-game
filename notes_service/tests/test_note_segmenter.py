"""Unit tests for note_segmenter using synthetic f0 tracks (no audio, no model)."""

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
import pytest

from note_segmenter import Note, SegmenterParams, hz_to_midi, segment_notes

HOP = 0.016


def _midi_to_hz(midi: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def build_track(
    spec: Sequence[tuple[str, float, float, float]],
    *,
    vibrato_st: float = 0.0,
    vibrato_hz: float = 5.5,
    noise_st: float = 0.0,
    seed: int = 1,
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """
    Build (timestamps, f0_hz, confidence) from segments.

    spec items: ("note", midi, 0, seconds) | ("glide", from_midi, to_midi, seconds) | ("rest", 0, 0, seconds).
    """
    rng = np.random.default_rng(seed)
    midi: list[float] = []
    voiced: list[bool] = []
    for kind, a, b, secs in spec:
        n = round(secs / HOP)
        if kind == "note":
            midi += [a] * n
            voiced += [True] * n
        elif kind == "glide":
            midi += list(np.linspace(a, b, n))
            voiced += [True] * n
        else:
            midi += [60.0] * n
            voiced += [False] * n
    t = np.arange(len(midi), dtype=np.float64) * HOP
    m = (
        np.asarray(midi, dtype=np.float64)
        + vibrato_st * np.sin(2 * np.pi * vibrato_hz * t)
        + rng.normal(0, noise_st, len(midi))
    )
    v = np.asarray(voiced, dtype=np.bool_)
    f0 = np.where(v, _midi_to_hz(m), 0.0).astype(np.float64)
    conf = np.where(v, 0.95, 0.05).astype(np.float64)
    return t, f0, conf


def pitches(notes: list[Note]) -> list[int]:
    return [n.pitch for n in notes]


def test_hz_to_midi_reference_pitches() -> None:
    assert hz_to_midi(440.0) == pytest.approx(69.0)
    assert hz_to_midi(261.6256) == pytest.approx(60.0, abs=1e-3)


def test_steady_notes_with_rests() -> None:
    spec = [("note", 60, 0, 0.5), ("rest", 0, 0, 0.2), ("note", 64, 0, 0.5), ("rest", 0, 0, 0.2), ("note", 67, 0, 0.5)]
    notes = segment_notes(*build_track(spec))
    assert pitches(notes) == [60, 64, 67]
    assert notes[0].start == pytest.approx(0.0, abs=0.02)
    assert notes[0].duration == pytest.approx(0.5, abs=0.04)
    assert notes[1].start == pytest.approx(0.7, abs=0.04)


def test_adjacent_notes_split_without_rest() -> None:
    spec = [("note", 60, 0, 0.5), ("note", 62, 0, 0.5), ("note", 60, 0, 0.5)]
    notes = segment_notes(*build_track(spec))
    assert pitches(notes) == [60, 62, 60]
    assert notes[1].start == pytest.approx(0.5, abs=0.06)


@pytest.mark.parametrize("depth", [0.3, 0.5, 0.7])
def test_vibrato_does_not_split_a_note(depth: float) -> None:
    spec = [("note", 64, 0, 1.5), ("note", 67, 0, 1.5)]
    notes = segment_notes(*build_track(spec, vibrato_st=depth, noise_st=0.05))
    assert pitches(notes) == [64, 67]


def test_vibrato_around_a_quarter_tone_offset_picks_nearest_semitone() -> None:
    spec = [("note", 60.2, 0, 1.0)]
    notes = segment_notes(*build_track(spec, vibrato_st=0.5))
    assert pitches(notes) == [60]


def test_glide_between_notes_keeps_stable_endpoints_only() -> None:
    spec = [("note", 60, 0, 0.6), ("glide", 60, 67, 0.35), ("note", 67, 0, 0.6)]
    notes = segment_notes(*build_track(spec, vibrato_st=0.2))
    # Staircase fragments from the slide are shorter than min_note_s and dropped.
    assert pitches(notes)[0] == 60
    assert pitches(notes)[-1] == 67
    assert len(notes) <= 4
    assert all(n.duration >= SegmenterParams().min_note_s - 1e-6 for n in notes)


def test_short_glide_scoop_into_note() -> None:
    spec = [("glide", 62, 65, 0.06), ("note", 65, 0, 0.6)]
    notes = segment_notes(*build_track(spec))
    assert pitches(notes) == [65]


def test_octave_blip_and_dropout_are_smoothed() -> None:
    t, f0, conf = build_track([("note", 60, 0, 1.0)])
    f0[20] *= 2  # one-frame octave error
    conf[30] = 0.0  # one-frame voicing dropout
    f0[30] = 0.0
    notes = segment_notes(t, f0, conf)
    assert pitches(notes) == [60]
    assert len(notes) == 1


def test_short_blips_are_dropped() -> None:
    t, f0, conf = build_track([("rest", 0, 0, 0.3), ("note", 65, 0, 0.04), ("rest", 0, 0, 0.3)])
    assert segment_notes(t, f0, conf) == []


def test_low_confidence_is_unvoiced() -> None:
    t, f0, conf = build_track([("note", 60, 0, 1.0)])
    assert segment_notes(t, f0, conf * 0.1) == []


def test_repeated_same_note_with_gap_stays_two_notes() -> None:
    spec = [("note", 60, 0, 0.4), ("rest", 0, 0, 0.15), ("note", 60, 0, 0.4)]
    assert pitches(segment_notes(*build_track(spec))) == [60, 60]


def test_synthetic_melody_with_vibrato_and_noise_matches_truth() -> None:
    truth = [57, 60, 64, 67, 72, 69, 65, 62, 55, 59]
    spec: list[tuple[str, float, float, float]] = []
    for m in truth:
        spec += [("note", m, 0, 0.5), ("rest", 0, 0, 0.1)]
    notes = segment_notes(*build_track(spec, vibrato_st=0.4, noise_st=0.1))
    assert pitches(notes) == truth


def test_empty_and_mismatched_inputs() -> None:
    assert segment_notes([], [], []) == []
    with pytest.raises(ValueError, match="same length"):
        segment_notes([0.0, 0.016], [440.0], [1.0, 1.0])


def test_params_are_respected() -> None:
    spec = [("note", 60, 0, 0.2)]
    t, f0, conf = build_track(spec)
    assert len(segment_notes(t, f0, conf)) == 1
    assert segment_notes(t, f0, conf, SegmenterParams(min_note_s=0.5)) == []


def test_median_width_of_one_leaves_the_track_unsmoothed() -> None:
    t, f0, conf = build_track([("note", 60, 0, 1.0)])
    assert pitches(segment_notes(t, f0, conf, SegmenterParams(median_frames=1))) == [60]


def test_a_single_voiced_frame_is_too_short_to_be_a_note() -> None:
    t, f0, conf = build_track([("rest", 0, 0, 0.3), ("note", 65, 0, HOP), ("rest", 0, 0, 0.3)])
    assert segment_notes(t, f0, conf) == []


def test_drift_inside_one_semitone_splits_and_merges_back_into_one_note() -> None:
    """A step of 0.4 st splits at a tight threshold, but both halves round to 60, so they are merged again."""
    t, f0, conf = build_track([("note", 60.0, 0, 0.5), ("note", 60.4, 0, 0.5)])
    notes = segment_notes(t, f0, conf, SegmenterParams(split_semitones=0.3, split_frames=2))
    assert pitches(notes) == [60]
    assert notes[0].duration == pytest.approx(1.0, abs=0.05)
