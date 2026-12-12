"""
Your music folder: find the audio files in it and read what they already carry.

For each file: title, artist and album from its tags (or "Artist - Title" from the filename), its length, whether it
has lyrics (a ``.lrc`` file beside it first, then lyrics embedded in its tags; ``synced`` when they have timestamps),
and whether it has cover art (embedded, or a cover/folder/front image in its folder). Files are read with mutagen and
only re-read when their size or modification time changes. Nothing outside the folder is ever read: symlinks that
lead out are skipped, and every path from a request is checked.
"""

import contextlib
import hashlib
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import mutagen
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

from music_timing import Sidecar, read_sidecar
from settings import get_settings

AUDIO_EXTENSIONS = frozenset({".mp3", ".flac", ".m4a", ".mp4", ".aac", ".ogg", ".oga", ".opus", ".wav", ".aiff", ".aif"})
COVER_STEMS = ("cover", "folder", "front", "album")
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_FILES = 20000
_TIMESTAMP = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")

Lyrics = Literal["synced", "plain"] | None


class OutsideFolderError(ValueError):
    """A path that would lead out of the music folder."""


@dataclass(frozen=True)
class MusicFile:
    path: str  # relative to the music folder, with forward slashes
    title: str
    artist: str | None
    album: str | None
    duration: float | None
    lyrics: Lyrics
    lyrics_from: str | None  # "lrc file" or "embedded"
    art_from: str | None  # "embedded" or "folder"
    size: int
    has_word_timing: bool = False
    has_pitch: bool = False


@dataclass(frozen=True)
class Changes:
    """What a folder holds now compared with what was known: new or changed files (with their mtime in ns), the paths
    whose size and mtime are as before, and the known paths that are gone (or no longer readable audio)."""

    read: list[tuple[MusicFile, int]] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)


def inside(root: Path, relative: str) -> Path:
    """The real path of ``relative`` within ``root``; OutsideFolderError if it would leave it."""
    base = os.path.realpath(root)
    if not relative or "\0" in relative or os.path.isabs(relative):
        raise OutsideFolderError(relative)
    # realpath only normalises (it follows links without opening anything); the check comes before any other use
    target = os.path.realpath(os.path.join(base, relative))
    # only what passes this startswith check leaves here: CodeQL reads it as the guard on every later use
    if target.startswith(base + os.sep):
        return Path(target)
    if target == base:
        return Path(base)
    raise OutsideFolderError(relative)


def lyrics_kind(text: str | None) -> Lyrics:
    if not text or not text.strip():
        return None
    return "synced" if _TIMESTAMP.search(text) else "plain"


def names_from_filename(path: Path) -> tuple[str | None, str]:
    stem = path.stem.replace("_", " ").strip()
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return artist.strip() or None, title.strip() or stem
    return None, stem


def _text(value: object) -> str | None:
    """The first piece of text in a tag value (ID3 frame, list or string)."""
    if value is None:
        return None
    if hasattr(value, "text"):
        value = value.text
    if isinstance(value, list):
        value = value[0] if value else None
    text = str(value).strip() if value is not None else ""
    return text or None


def _lrc_of(synced: list[tuple[str, int]]) -> str:
    """ID3 synchronised lyrics (text and milliseconds) as LRC text."""
    return "\n".join(f"[{ms // 60000:02d}:{ms % 60000 / 1000:05.2f}]{text.strip()}" for text, ms in synced)


def _open_audio(path: Path) -> mutagen.FileType | None:
    """The file as mutagen reads it; None if it is not audio mutagen can read."""
    try:
        audio: mutagen.FileType | None = mutagen.File(path)
    except (mutagen.MutagenError, OSError):
        return None
    return audio


def _read_tags(audio: mutagen.FileType) -> dict[str, Any]:
    """title/artist/album, lyrics text or kind, and embedded art bytes, whatever the tag format."""
    tags = audio.tags
    out: dict[str, Any] = {"title": None, "artist": None, "album": None, "lyrics": None, "lyrics_text": None, "art": None}
    if tags is None:
        pictures = getattr(audio, "pictures", None)
        if pictures:
            out["art"] = (pictures[0].data, pictures[0].mime)
        return out
    if isinstance(tags, ID3):
        out["title"], out["artist"], out["album"] = (_text(tags.get(k)) for k in ("TIT2", "TPE1", "TALB"))
        if tags.getall("SYLT"):
            out["lyrics_text"] = _lrc_of(tags.getall("SYLT")[0].text)
        else:
            out["lyrics_text"] = "\n".join(frame.text for frame in tags.getall("USLT")) or None
        apic = tags.getall("APIC")
        if apic:
            out["art"] = (apic[0].data, apic[0].mime or "image/jpeg")
    elif isinstance(audio, MP4):
        out["title"], out["artist"], out["album"] = (_text(tags.get(k)) for k in ("\xa9nam", "\xa9ART", "\xa9alb"))
        out["lyrics_text"] = _text(tags.get("\xa9lyr"))
        covers = tags.get("covr")
        if covers:
            cover = covers[0]
            out["art"] = (bytes(cover), "image/png" if cover.imageformat == cover.FORMAT_PNG else "image/jpeg")
    else:  # Vorbis comments (FLAC, Ogg, Opus) and anything dict-like

        def get(key: str) -> str | None:
            return _text(tags.get(key))

        out["title"], out["artist"], out["album"] = get("title"), get("artist"), get("album")
        out["lyrics_text"] = get("lyrics") or get("unsyncedlyrics")
        if isinstance(audio, FLAC) and audio.pictures:
            out["art"] = (audio.pictures[0].data, audio.pictures[0].mime or "image/jpeg")
    out["lyrics"] = lyrics_kind(out["lyrics_text"])
    return out


def _small_file(path: Path, cap: int, base: Path) -> bool:
    """Whether ``path`` is a file inside ``base`` (links out of it do not count) of at most ``cap`` bytes."""
    real, root = os.path.realpath(path), os.path.realpath(base)
    if real.startswith(root + os.sep):  # checked before any filesystem call on the path (the root itself is no file)
        return os.path.isfile(real) and os.path.getsize(real) <= cap
    return False


def _sidecar_bytes(path: Path, base: Path) -> bytes | None:
    """A sidecar file's bytes when it is a small file inside ``base``; None otherwise (or when it cannot be read)."""
    real, root = os.path.realpath(path), os.path.realpath(base)
    if not real.startswith(root + os.sep):  # the file is read through the path that was checked, never the original
        return None
    if not (os.path.isfile(real) and os.path.getsize(real) <= get_settings().max_sidecar_bytes):
        return None
    with contextlib.suppress(OSError), open(real, "rb") as file:
        return file.read()
    return None


def _sidecar_text(song: Path, base: Path) -> str | None:
    """The text of the ``.lrc`` file beside ``song`` (inside ``base``, at most the max_sidecar_bytes setting); None if none."""
    data = _sidecar_bytes(song.with_suffix(".lrc"), base)
    return data.decode(errors="replace") or None if data is not None else None


def _folder_cover(folder: Path, base: Path) -> Path | None:
    cap = get_settings().max_cover_bytes
    try:
        images = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES and _small_file(p, cap, base))
    except OSError:
        return None
    for stem in COVER_STEMS:
        for image in images:
            if image.stem.lower() == stem:
                return image
    return None


class MusicScanner:
    """Scans one music folder; keeps what it read until a file's size or modification time changes."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self._cache: dict[str, tuple[int, int, MusicFile]] = {}
        self._digests: dict[str, tuple[int, int, str]] = {}  # path -> (size, mtime, SHA-256 of the file)
        self.reads = 0  # files actually opened, for tests

    def _audio_paths(self) -> list[Path]:
        base = self.root.resolve()
        found: list[Path] = []
        for folder, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(files):
                path = Path(folder) / name
                if name.startswith(".") or path.suffix.lower() not in AUDIO_EXTENSIONS:
                    continue
                if path.is_symlink() and not path.resolve().is_relative_to(base):
                    continue
                found.append(path)
                if len(found) >= MAX_FILES:
                    return found
        return found

    def changes(self, known: Mapping[str, tuple[int, int]], on_progress: Callable[[int, int], None] | None = None) -> Changes:
        """Compare the folder with ``known`` (path -> (size, mtime_ns)) and read only the files that differ.

        ``on_progress(done, total)`` is called after each file. FileNotFoundError when the folder itself is missing, so an
        unmounted drive is not mistaken for an emptied folder.
        """
        if not self.root.is_dir():
            raise FileNotFoundError(self.root.name)
        base = self.root.resolve()
        paths = self._audio_paths()
        found = Changes()
        seen: set[str] = set()
        for done, path in enumerate(paths, 1):
            relative = path.relative_to(base).as_posix()
            try:
                stat = path.stat()
            except OSError:
                continue
            if known.get(relative) == (stat.st_size, stat.st_mtime_ns):
                found.unchanged.append(relative)
                seen.add(relative)
            elif (file := self._read(path, relative, stat.st_size, base)) is not None:
                found.read.append((file, stat.st_mtime_ns))
                seen.add(relative)
            if on_progress:
                on_progress(done, len(paths))
        found.gone.extend(sorted(set(known) - seen))
        return found

    def _unchanged(self, relative: str, stat: os.stat_result) -> tuple[int, int, MusicFile] | None:
        """What was read of ``relative`` before, when its size and modification time are still the same."""
        cached = self._cache.get(relative)
        return cached if cached and cached[0] == stat.st_size and cached[1] == stat.st_mtime_ns else None

    def _read(self, path: Path, relative: str, size: int, base: Path) -> MusicFile | None:
        self.reads += 1
        audio = _open_audio(path)
        if audio is None:
            return None
        tags = _read_tags(audio)
        guessed_artist, guessed_title = names_from_filename(path)
        lyrics, lyrics_from = tags["lyrics"], "embedded" if tags["lyrics"] else None
        sidecar = read_sidecar(path, lambda sidecar: _sidecar_bytes(sidecar, base))
        if sidecar:
            lyrics, lyrics_from = "synced", sidecar.source
        elif sidecar_kind := lyrics_kind(_sidecar_text(path, base)):  # an .lrc with no timestamps: plain words
            lyrics, lyrics_from = sidecar_kind, "lrc file"
        art_from = "embedded" if tags["art"] else ("folder" if _folder_cover(path.parent, base) else None)
        length = getattr(audio.info, "length", None)
        return MusicFile(
            path=relative,
            title=tags["title"] or guessed_title,
            artist=tags["artist"] or (guessed_artist if not tags["title"] else None),
            album=tags["album"],
            duration=round(length, 3) if length else None,
            lyrics=lyrics,
            lyrics_from=lyrics_from,
            art_from=art_from,
            size=size,
            has_word_timing=bool(sidecar and sidecar.has_word_timing),
            has_pitch=bool(sidecar and sidecar.has_pitch),
        )

    def scan(self) -> list[MusicFile]:
        """Every readable audio file, sorted by artist, album and path."""
        if not self.root.is_dir():
            return []
        base = self.root.resolve()
        seen: dict[str, tuple[int, int, MusicFile]] = {}
        for path in self._audio_paths():
            relative = path.relative_to(base).as_posix()
            try:
                stat = path.stat()
            except OSError:
                continue
            cached = self._unchanged(relative, stat)
            if cached:
                seen[relative] = cached
                continue
            found = self._read(path, relative, stat.st_size, base)
            if found is not None:
                seen[relative] = (stat.st_size, stat.st_mtime_ns, found)
        self._cache = seen
        files = [entry[2] for entry in seen.values()]
        return sorted(files, key=lambda f: ((f.artist or "").casefold(), (f.album or "").casefold(), f.path.casefold()))

    def _audio_file(self, relative: str) -> Path | None:
        """The real path of an audio file in the folder; None if it is not one (OutsideFolderError if it leaves the folder)."""
        path = inside(self.root, relative)
        return path if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS else None

    def get(self, relative: str) -> MusicFile | None:
        """One file, read now (or from the cache if it has not changed); None if it is not readable audio."""
        path = self._audio_file(relative)
        if path is None:
            return None
        base = self.root.resolve()
        relative = path.relative_to(base).as_posix()
        stat = path.stat()
        cached = self._unchanged(relative, stat)
        if cached:
            return cached[2]
        found = self._read(path, relative, stat.st_size, base)
        if found is not None:
            self._cache[relative] = (stat.st_size, stat.st_mtime_ns, found)
        return found

    def lyrics_text(self, relative: str) -> str | None:
        """A file's lyrics as text: the ``.lrc`` beside it, else the words in its tags (timed ones as LRC); None if none."""
        path = self._audio_file(relative)
        if path is None:
            return None
        if text := _sidecar_text(path, self.root.resolve()):
            return text
        audio = _open_audio(path)
        embedded: str | None = _read_tags(audio)["lyrics_text"] if audio is not None else None
        return embedded or None

    def sidecar(self, relative: str) -> Sidecar | None:
        """The timing sidecar beside a file (UltraStar, .lrc, .ttml, .ass), parsed; None if there is none."""
        path = self._audio_file(relative)
        if path is None:
            return None
        base = self.root.resolve()
        return read_sidecar(path, lambda sidecar: _sidecar_bytes(sidecar, base))

    def art(self, relative: str) -> tuple[bytes, str] | None:
        """A file's cover art (embedded first, then the folder's image) as (bytes, media type), or None."""
        path = self._audio_file(relative)
        if path is None:
            return None
        audio = _open_audio(path)
        if audio is not None:
            embedded: tuple[bytes, str] | None = _read_tags(audio)["art"]
            if embedded:
                return embedded
        cover = _folder_cover(path.parent, self.root.resolve())
        if cover is None:
            return None
        return cover.read_bytes(), IMAGE_TYPES[cover.suffix.lower()]

    def art_for_hashes(self, digests: set[str]) -> tuple[bytes, str] | None:
        """The cover art of the audio file whose SHA-256 is one of ``digests``, or None."""
        base = self.root.resolve()
        for path in self._audio_paths():
            if self._digest(path) in digests and (art := self.art(path.relative_to(base).as_posix())):
                return art
        return None

    def _digest(self, path: Path) -> str | None:
        """The file's SHA-256, read again only when its size or modification time changed; None if it cannot be read."""
        try:
            stat = path.stat()
            cached = self._digests.get(str(path))
            if cached and cached[:2] == (stat.st_size, stat.st_mtime_ns):
                return cached[2]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return None
        self._digests[str(path)] = (stat.st_size, stat.st_mtime_ns, digest)
        return digest
