"""Small real audio files with tags, for the music folder tests: WAV with ID3 frames, FLAC with Vorbis comments."""

import struct
import wave
from pathlib import Path

from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, SYLT, TALB, TIT2, TPE1, USLT, Encoding
from mutagen.wave import WAVE

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


def make_wav(
    path: Path,
    *,
    seconds: float = 2.0,
    title: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    plain_lyrics: str | None = None,
    synced_lyrics: list[tuple[str, int]] | None = None,
    art: bytes | None = None,
    sound: bytes | None = None,
) -> Path:
    """A WAV file with tags: silence of ``seconds``, or the WAV file ``sound`` (synth_wav) when given."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if sound is not None:
        path.write_bytes(sound)
    else:
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(b"\x00\x00" * int(8000 * seconds))
    audio = WAVE(path)
    audio.add_tags()
    tags = audio.tags
    assert tags is not None
    if title:
        tags.add(TIT2(encoding=Encoding.UTF8, text=title))
    if artist:
        tags.add(TPE1(encoding=Encoding.UTF8, text=artist))
    if album:
        tags.add(TALB(encoding=Encoding.UTF8, text=album))
    if plain_lyrics:
        tags.add(USLT(encoding=Encoding.UTF8, lang="eng", desc="", text=plain_lyrics))
    if synced_lyrics:
        tags.add(SYLT(encoding=Encoding.UTF8, lang="eng", format=2, type=1, desc="", text=synced_lyrics))
    if art:
        tags.add(APIC(encoding=Encoding.UTF8, mime="image/png", type=3, desc="cover", data=art))
    audio.save()
    return path


def make_flac(path: Path, *, seconds: float = 3.0, art: bytes | None = None, **comments: str) -> Path:
    """A FLAC file with only its metadata (enough for tag readers; there is no audio to play)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rate, total = 44100, int(44100 * seconds)
    packed = (rate << 44) | (1 << 41) | (15 << 36) | total  # 20-bit rate, channels-1, bits-1, 36-bit samples
    info = struct.pack(">HH", 4096, 4096) + b"\x00" * 6 + packed.to_bytes(8, "big") + b"\x00" * 16
    path.write_bytes(b"fLaC" + bytes([0x80]) + len(info).to_bytes(3, "big") + info)
    audio = FLAC(path)
    for key, value in comments.items():
        audio[key] = value
    if art:
        picture = Picture()
        picture.type = 3
        picture.mime = "image/png"
        picture.data = art
        audio.add_picture(picture)
    audio.save()
    return path
