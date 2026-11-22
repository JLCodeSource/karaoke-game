"""
Melody extraction with SwiftF0 (frame-level f0) + :mod:`note_segmenter`, MIDI written with mido.

SwiftF0 is a 132 KiB ONNX model that runs on CPU; no TensorFlow, torch or pretty-midi.
"""

from pathlib import Path
from typing import TYPE_CHECKING

import mido

from note_segmenter import Note, SegmenterParams, segment_notes

if TYPE_CHECKING:
    from swift_f0 import SwiftF0

_TICKS_PER_BEAT = 480
_TEMPO = 500_000  # 120 bpm: 1 second == 960 ticks
_VELOCITY = 90

_detector: "SwiftF0 | None" = None


def _get_detector() -> "SwiftF0":
    global _detector
    if _detector is None:
        from swift_f0 import SwiftF0

        _detector = SwiftF0(spin=False)
    return _detector


def detect_notes(audio_path: str | Path, params: SegmenterParams | None = None) -> list[Note]:
    """Run SwiftF0 on an audio file and segment the f0 track into notes."""
    result = _get_detector().detect_file(audio_path)
    return segment_notes(result.timestamps, result.pitch_hz, result.confidence, params)


def notes_to_json(notes: list[Note]) -> list[dict[str, float | int]]:
    """Notes in the service's JSON format: pitch (MIDI), start and duration in seconds."""
    return [{"pitch": n.pitch, "start": float(n.start), "duration": float(n.duration)} for n in notes]


def write_midi(notes: list[Note], path: str | Path) -> None:
    """Write notes as a single-track type-1 MIDI file at 120 bpm."""
    events: list[tuple[int, int, int]] = []  # (tick, order, pitch); order 0 = off before on at same tick
    for n in notes:
        on = round(n.start * 2 * _TICKS_PER_BEAT)
        off = max(on + 1, round(n.end * 2 * _TICKS_PER_BEAT))
        events.append((on, 1, n.pitch))
        events.append((off, 0, n.pitch))
    events.sort()

    track = mido.MidiTrack()
    track.append(mido.MetaMessage("set_tempo", tempo=_TEMPO, time=0))
    track.append(mido.Message("program_change", program=0, time=0))
    last = 0
    for tick, order, pitch in events:
        kind = "note_on" if order else "note_off"
        track.append(mido.Message(kind, note=pitch, velocity=_VELOCITY if order else 0, time=tick - last))
        last = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    mid = mido.MidiFile(type=1, ticks_per_beat=_TICKS_PER_BEAT)
    mid.tracks.append(track)
    mid.save(str(path))
