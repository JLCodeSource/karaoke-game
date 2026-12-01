"""A song file's cover art: the picture in its tags, else the cover/folder/front/album image beside it."""

from pathlib import Path

import mutagen
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

COVER_STEMS = ("cover", "folder", "front", "album")
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_COVER_BYTES = 10 * 1024 * 1024


def image_type(data: bytes) -> str | None:
    """The media type of a PNG, JPEG or WebP image, read from its first bytes; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _embedded(audio: mutagen.FileType) -> tuple[bytes, str] | None:
    tags = audio.tags
    if tags is None:
        pictures = getattr(audio, "pictures", None)
        return (pictures[0].data, pictures[0].mime) if pictures else None
    if isinstance(tags, ID3):
        frames = tags.getall("APIC")
        return (frames[0].data, frames[0].mime or "image/jpeg") if frames else None
    if isinstance(audio, MP4):
        covers = tags.get("covr")
        if not covers:
            return None
        return bytes(covers[0]), "image/png" if covers[0].imageformat == covers[0].FORMAT_PNG else "image/jpeg"
    if isinstance(audio, FLAC) and audio.pictures:
        return audio.pictures[0].data, audio.pictures[0].mime or "image/jpeg"
    return None


def _folder_image(folder: Path) -> Path | None:
    try:
        images = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES and p.is_file())
    except OSError:
        return None
    for stem in COVER_STEMS:
        for image in images:
            if image.stem.lower() == stem and image.stat().st_size <= MAX_COVER_BYTES:
                return image
    return None


def find_art(path: Path) -> tuple[bytes, str] | None:
    """The art in the file's tags, else the cover image in its folder, as (bytes, media type); None if no usable image."""
    try:
        audio = mutagen.File(path)
    except (mutagen.MutagenError, OSError):  # not audio mutagen can read
        audio = None
    found = _embedded(audio) if audio is not None else None
    if found is None and (image := _folder_image(path.parent)) is not None:
        found = image.read_bytes(), IMAGE_TYPES[image.suffix.lower()]
    if found is None or len(found[0]) > MAX_COVER_BYTES or image_type(found[0]) is None:
        return None
    return found
