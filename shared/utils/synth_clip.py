"""Synthesise the repository's test audio, so no recording has to be committed.

The clip is six plucked-string-like notes (the open strings of a guitar: E2 A2 D3 G3 B3 E4), one second each,
built from decaying harmonics with numpy. ``python -m shared.utils.synth_clip clip.wav --midi clip.mid`` writes the
audio and the matching reference MIDI file. The output is deterministic.
"""

import argparse
import subprocess
import wave
from pathlib import Path

import numpy as np

OPEN_STRINGS = (40, 45, 50, 55, 59, 64)  # MIDI pitches
NOTE_SECONDS = 1.0
SAMPLE_RATE = 22050


def midi_to_hz(pitch: float) -> float:
    return 440.0 * 2 ** ((pitch - 69) / 12)


def render_note(pitch: int, seconds: float = NOTE_SECONDS, rate: int = SAMPLE_RATE, partials: int = 8) -> np.ndarray:
    """One note: harmonics with 1/k weights that decay faster the higher they are, after a 10 ms attack."""
    t = np.arange(int(seconds * rate)) / rate
    f0 = midi_to_hz(pitch)
    wave_ = np.zeros_like(t)
    for k in range(1, partials + 1):
        if k * f0 < rate / 2:
            wave_ += np.sin(2 * np.pi * k * f0 * t) * np.exp(-t * (0.8 + 0.6 * k)) / k
    attack = np.minimum(1.0, t / 0.01)
    release = np.minimum(1.0, (seconds - t) / 0.02)
    return wave_ * attack * release


def render_clip(pitches: tuple[int, ...] = OPEN_STRINGS, rate: int = SAMPLE_RATE) -> np.ndarray:
    """The clip as float32 samples in [-1, 1]."""
    audio = np.concatenate([render_note(pitch, rate=rate) for pitch in pitches])
    clip: np.ndarray = (audio / np.max(np.abs(audio)) * 0.8).astype(np.float32)
    return clip


def write_wav(path: str | Path, audio: np.ndarray | None = None, rate: int = SAMPLE_RATE) -> Path:
    """Write mono 16-bit PCM."""
    samples = render_clip(rate=rate) if audio is None else audio
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.tobytes())
    return Path(path)


def write_damaged_mp3(path: str | Path, seconds: int = 40) -> Path:
    """A tone as an MP3 whose middle holds a run of garbage bytes: frames a decoder such as libmpg123 gives up at."""
    wav = write_wav(
        Path(path).with_suffix(".wav"), np.tile(np.sin(np.linspace(0, 2000, SAMPLE_RATE)).astype("float32"), seconds)
    )
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-b:a", "128k", str(path)], check=True)  # noqa: S603, S607
    data = bytearray(Path(path).read_bytes())
    middle = len(data) // 2
    data[middle : middle + 600] = bytes(range(256)) * 2 + bytes(88)
    Path(path).write_bytes(bytes(data))
    return Path(path)


def write_reference_midi(path: str | Path, pitches: tuple[int, ...] = OPEN_STRINGS, ticks_per_beat: int = 480) -> Path:
    """MIDI file with the same notes: at the default 120 bpm, two beats last one second."""
    from mido import Message, MidiFile, MidiTrack

    midi = MidiFile(ticks_per_beat=ticks_per_beat)
    track = MidiTrack()
    midi.tracks.append(track)
    for pitch in pitches:
        track.append(Message("note_on", note=pitch, velocity=64, time=0))
        track.append(Message("note_off", note=pitch, velocity=64, time=int(ticks_per_beat * 2 * NOTE_SECONDS)))
    midi.save(str(path))
    return Path(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", help="output .wav path")
    parser.add_argument("--midi", help="also write the reference MIDI file here")
    args = parser.parse_args()
    write_wav(args.wav)
    if args.midi:
        write_reference_midi(args.midi)


if __name__ == "__main__":
    main()
