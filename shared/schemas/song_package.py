"""The song package: what a client sends to ``POST /api/v1/songs``.

A package is a multipart request with a ``manifest`` (``manifest.json``), an ``audio`` file and, optionally, a
``lyrics`` file (``lyrics.json``) and pre-made ``vocals`` and ``accompaniment`` stems. The manifest carries
descriptive metadata only; unknown fields are rejected so that nothing but the documented fields is stored.
"""

import json
import re
from pathlib import PurePosixPath
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from shared.separation_options import DEFAULT_OPTION, get_option

AUDIO_EXTENSIONS = (".mp3", ".flac", ".wav", ".m4a", ".ogg")
STEM_EXTENSION = ".mp3"
SONG_ID_PATTERN = re.compile(r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


# A separation quality is the name of an option in the registry (shared/separation_options.py), checked when validated.
SeparationQuality = Annotated[str, AfterValidator(lambda name: get_option(name).name)]


class SongManifest(BaseModel):
    """``manifest.json``: metadata about the song."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    artist: str | None = Field(default=None, max_length=200)
    language: str | None = Field(default=None, max_length=16)
    duration: float | None = Field(default=None, gt=0, le=3600 * 4)
    notes: str | None = Field(default=None, max_length=500, description="Free-form notes about the song")
    quality: SeparationQuality = Field(default=DEFAULT_OPTION, description="Separation preset used when no stems are supplied")


class LyricItem(BaseModel):
    """One timed piece of lyrics: a word or a whole line."""

    text: str = Field(min_length=1)
    start: float = Field(ge=0)
    duration: float = Field(default=0.4, gt=0)


class LyricsError(ValueError):
    """Raised when a lyrics document cannot be understood."""


def normalize_lyrics(raw: object) -> list[LyricItem]:
    """Turn any accepted lyrics document into a list of timed items.

    Accepted shapes: a list of ``{text, start, duration}`` objects (``duration`` optional), or an object with
    that list under ``lyrics`` (a wrapped document shape, with extra fields such as ``metadata``).
    Items without text are dropped; the result is sorted by start time.
    """
    items = raw.get("lyrics") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        msg = "lyrics must be a list of {text, start, duration} objects"
        raise LyricsError(msg)
    parsed: list[LyricItem] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            msg = f"lyrics[{index}] is not an object"
            raise LyricsError(msg)
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        try:
            parsed.append(LyricItem(**{**item, "text": text}))
        except ValueError as err:
            msg = f"lyrics[{index}] is invalid: {err}"
            raise LyricsError(msg) from err
    return sorted(parsed, key=lambda lyric: lyric.start)


def parse_lyrics(data: bytes | str) -> list[LyricItem]:
    """Parse the bytes of a ``lyrics.json`` file."""
    try:
        return normalize_lyrics(json.loads(data))
    except json.JSONDecodeError as err:
        msg = f"lyrics is not valid JSON: {err}"
        raise LyricsError(msg) from err


def audio_extension(filename: str | None, allowed: tuple[str, ...] = AUDIO_EXTENSIONS) -> str | None:
    """The lower-case extension of ``filename`` if it is one of ``allowed``, else None."""
    suffix = PurePosixPath(filename or "").suffix.lower()
    return suffix if suffix in allowed else None


class StoredSong(BaseModel):
    """What the game stores about a song next to its audio (``<song_id>.manifest.json`` in the source bucket)."""

    song_id: str
    audio_key: str
    has_lyrics: bool = False
    has_stems: bool = False
    active_option: str | None = None  # the separation option whose stems play; None: stems with the plain keys
    created_at: float
    manifest: SongManifest

    @field_validator("song_id")
    @classmethod
    def _uuid_like(cls, value: str) -> str:
        if not SONG_ID_PATTERN.fullmatch(value):
            msg = "song_id must be a lower-case UUID"
            raise ValueError(msg)
        return value
