"""Small real audio for upload tests, synthesised so no recording is committed, and broken copies of it."""

import io
import struct
import wave

import numpy as np

from shared.utils.synth_clip import SAMPLE_RATE, render_note

_MP3_FRAME = b"\xff\xfb\x90\x00" + bytes(413)  # one silent MPEG-1 layer III frame: 128 kbit/s, 44.1 kHz


def synth_wav(seconds: float = 0.25) -> bytes:
    """A short synthesised note as mono 16-bit WAV bytes."""
    pcm = (np.clip(render_note(45, seconds=seconds), -1, 1) * 32767).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(pcm.tobytes())
    return out.getvalue()


def synth_mp3(frames: int = 3) -> bytes:
    """A few silent MP3 frames: enough for a parser to find the stream."""
    return _MP3_FRAME * frames


WAV = synth_wav()
MP3 = synth_mp3()


def wav_declaring(seconds: float, *, real_seconds: float = 0.05) -> bytes:
    """A WAV whose header promises ``seconds`` of audio but which holds only ``real_seconds`` of it.

    Decoders trust the header to size their buffers, so a few KB can claim hours: the cheapest way to exhaust a server.
    """
    real = synth_wav(real_seconds)[44:]  # the PCM of the real note, without its own 44-byte header
    declared = int(seconds * SAMPLE_RATE) * 2
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + declared)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16)
    )
    return header + b"data" + struct.pack("<I", declared) + real
