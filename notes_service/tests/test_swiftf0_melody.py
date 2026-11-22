"""Tests for the SwiftF0 melody pipeline: MIDI writing and the guitar-open-strings reference."""

from pathlib import Path

import mido
import numpy as np
import numpy.typing as npt
import pytest
import soundfile as sf

from note_segmenter import Note
from swiftf0_melody import detect_notes, notes_to_json, write_midi


def _read_midi(path: Path) -> list[tuple[int, float, float]]:
    """Return (pitch, start_s, end_s) from a MIDI file with a single tempo."""
    mid = mido.MidiFile(str(path))
    tempo = 500_000
    seconds = 0.0
    open_notes: dict[int, float] = {}
    out: list[tuple[int, float, float]] = []
    for msg in mido.merge_tracks(mid.tracks):
        seconds += mido.tick2second(msg.time, mid.ticks_per_beat, tempo)
        if msg.type == "set_tempo":
            tempo = msg.tempo
        elif msg.type == "note_on" and msg.velocity:
            open_notes[msg.note] = seconds
        elif msg.type in ("note_off", "note_on"):
            out.append((msg.note, open_notes.pop(msg.note), seconds))
    return out


def test_write_midi_roundtrip(tmp_path: Path) -> None:
    notes = [Note(60, 0.0, 0.5), Note(64, 0.5, 1.25), Note(60, 2.0, 2.1)]
    path = tmp_path / "out.mid"
    write_midi(notes, path)
    got = _read_midi(path)
    assert [g[0] for g in got] == [60, 64, 60]
    for (_, start, end), note in zip(got, notes, strict=True):
        assert start == pytest.approx(note.start, abs=0.005)
        assert end == pytest.approx(note.end, abs=0.005)


def test_write_midi_empty(tmp_path: Path) -> None:
    path = tmp_path / "empty.mid"
    write_midi([], path)
    assert _read_midi(path) == []


def test_notes_to_json_format() -> None:
    assert notes_to_json([Note(60, 1.0, 2.5)]) == [{"pitch": 60, "start": 1.0, "duration": 1.5}]


@pytest.mark.data
def test_guitar_open_strings_match_reference_midi(tmp_path: Path, open_strings_wav: Path, open_strings_midi: Path) -> None:
    ref = _read_midi(open_strings_midi)
    notes = detect_notes(open_strings_wav)
    assert [n.pitch for n in notes] == [r[0] for r in ref]
    for note, (_, start, _end) in zip(notes, ref, strict=True):
        assert note.start == pytest.approx(start, abs=0.1)

    out = tmp_path / "out.mid"
    write_midi(notes, out)
    assert [n[0] for n in _read_midi(out)] == [r[0] for r in ref]


@pytest.mark.data
def test_synthetic_sung_phrase_with_vibrato(tmp_path: Path) -> None:
    """End to end through the real SwiftF0 model on a harmonic tone with vibrato and a gap."""
    sr = 16000
    truth = [57, 62, 66, 64]
    audio: list[npt.NDArray[np.float64]] = []
    for midi in truth:
        t = np.arange(int(0.6 * sr)) / sr
        f0 = 440.0 * 2 ** ((midi + 0.35 * np.sin(2 * np.pi * 5.5 * t) - 69) / 12)
        phase = 2 * np.pi * np.cumsum(f0) / sr
        tone = np.zeros_like(t)
        for h in range(1, 6):
            tone += np.sin(h * phase) / h
        audio.append(tone * 0.3)
        audio.append(np.zeros(int(0.15 * sr)))
    path = tmp_path / "phrase.wav"
    sf.write(path, np.concatenate(audio).astype(np.float32), sr)
    assert [n.pitch for n in detect_notes(path)] == truth
