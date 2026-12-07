"""Reading UltraStar ``.txt`` song files into lyric lines, word timing and a note list.

The format (UltraStar Format Specification, versions 0.x and 1.0.0, https://usdx.eu/format/):

* header lines ``#TAG:value`` (``#TITLE``, ``#ARTIST``, ``#MP3`` or, from 1.0.0, ``#AUDIO``, ``#BPM``, ``#GAP``, ...)
* note lines ``<type> <start beat> <length in beats> <pitch> <syllable>``: ``:`` normal, ``*`` golden, ``F`` freestyle,
  ``R`` rap and ``G`` golden rap
* ``- <beat> [<offset>]`` ends the line being sung; ``P1`` / ``P2`` start a duet part; ``E`` ends the song.

Timing: the file's BPM counts quarter beats, so one beat lasts ``60000 / (BPM * 4)`` ms, and ``GAP`` (ms) is where
beat 0 sits in the audio. Pitch is in semitones, 0 being C4, which is MIDI note 60 (the spec's "C = 0" is middle C).
In relative mode (``#RELATIVE:YES``, a 0.x feature that is honoured whatever the version) the beats of each line count
from an offset that every ``-`` line moves on by its second number.

Everything here is bounded: the input size, the note count, every number and the song's length.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import groupby

from lookups import TimedLine, TimedWord
from lyric_formats import aligned_lines
from models import MelodyNote
from shared.schemas.lyric_alignment import TimedLyrics, WordTimedLyrics
from shared.schemas.song_package import LyricItem

MAX_BYTES = 1_000_000
MAX_NOTES = 20_000  # what a melody correction may hold, too
MAX_BEAT = 10_000_000  # of any start, length or offset
MAX_BPM = 10_000.0
MAX_GAP_MS = 3_600_000.0
MAX_SECONDS = 4 * 3600  # the longest song a manifest allows
MAX_SYLLABLE = 200
MAX_TAG = 500
C4 = 60  # MIDI number of pitch 0

# the encodings a header may name (anything else is not looked up)
_ENCODINGS = {
    "UTF8": "utf-8",
    "UTF-8": "utf-8",
    "CP1252": "cp1252",
    "WINDOWS-1252": "cp1252",
    "CP1250": "cp1250",
    "CP1251": "cp1251",
    "ISO-8859-1": "latin-1",
    "LATIN1": "latin-1",
}
_ENCODING_TAG = re.compile(rb"^#ENCODING:[ \t]*([^\r\n]*)", re.IGNORECASE | re.MULTILINE)
_NOTE = re.compile(r"^([:*FRG])[ \t]+(-?\d+)[ \t]+(-?\d+)[ \t]+(-?\d+)(?: (.*))?$")
_BREAK = re.compile(r"^-[ \t]*(-?\d+)(?:[ \t]+(-?\d+))?[ \t]*$")
_PART = re.compile(r"^P([12])\s*$")
_UNKNOWN_NOTE = re.compile(r"^[A-Za-z][ \t]+-?\d")


class UltraStarError(ValueError):
    """The file is not an UltraStar song this game can read."""


@dataclass(frozen=True)
class UltraStarNote:
    start: float  # seconds from the start of the audio
    duration: float
    pitch: int  # MIDI
    text: str  # the syllable, as written (a leading or trailing space marks a word edge)
    part: int = 1
    golden: bool = False
    freestyle: bool = False
    rap: bool = False
    line: int = 0  # index of the line it belongs to, within its part


@dataclass(frozen=True)
class UltraStarSong:
    title: str
    artist: str | None
    audio: str | None
    bpm: float
    gap: float  # ms
    video: str | None
    cover: str | None
    language: str | None
    version: str | None
    relative: bool
    duet: bool
    notes: list[UltraStarNote] = field(default_factory=list)

    def _lines(self) -> list[TimedLine]:
        """Every sung line of every part, in time order, with the words its syllables make."""
        lines = []
        for _, group in groupby(self.notes, key=lambda n: (n.part, n.line)):
            line = _line_of(list(group))
            if line is not None:
                lines.append(line)
        return sorted(lines, key=lambda line: line.start)

    def lyric_lines(self) -> list[LyricItem]:
        return [LyricItem(text=line.text, start=line.start, duration=line.duration) for line in self._lines()]

    def word_lyrics(self) -> WordTimedLyrics:
        return WordTimedLyrics(lines=aligned_lines(self._lines()), source="ultrastar")

    def melody(self) -> list[MelodyNote]:
        return [_melody_note(n) for n in sorted(self.notes, key=lambda n: n.start)]


def _melody_note(n: UltraStarNote) -> MelodyNote:
    return MelodyNote(
        pitch=n.pitch, start=n.start, duration=n.duration, part=n.part, golden=n.golden, freestyle=n.freestyle, rap=n.rap
    )


def _line_of(notes: list[UltraStarNote]) -> TimedLine | None:
    """One line from its notes: a syllable that starts or follows a space begins a word, a ``~`` holds the last one."""
    words: list[tuple[str, float, float]] = []  # text, start, end
    edge = True  # the next syllable begins a word
    for note in notes:
        end = note.start + note.duration
        piece = note.text.strip()
        if piece == "~" and words:
            text, start, _ = words[-1]
            words[-1] = (text, start, end)
        elif piece and piece != "~":
            if edge or note.text.startswith(" "):
                words.append((piece, note.start, end))
            else:
                text, start, _ = words[-1]
                words[-1] = (text + piece, start, end)
        edge = note.text.endswith(" ") or (edge and not piece)
    if not words:
        return None
    start = round(words[0][1], 3)
    return TimedLine(
        text=" ".join(text for text, _, _ in words),
        start=start,
        duration=round(max(end for _, _, end in words) - words[0][1], 3),
        words=tuple(TimedWord(text=text, start=round(s, 3), duration=round(e - s, 3)) for text, s, e in words),
    )


def _decode(data: bytes) -> str:
    """The text: UTF-8 (with or without a byte order mark), or the encoding the header names, or else cp1252."""
    try:
        if data.startswith(b"\xef\xbb\xbf"):
            return data.decode("utf-8-sig")
        named = _ENCODING_TAG.search(data[:4096])
        known = _ENCODINGS.get(named.group(1).decode("latin-1").strip().upper()) if named else None
        if known is not None:
            return data.decode(known)
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("cp1252")  # the usual encoding of older song files
    except UnicodeDecodeError as err:
        msg = "the file is not valid text in its encoding"
        raise UltraStarError(msg) from err


def _number(value: str | None, name: str, *, low: float, high: float) -> float:
    try:
        number = float((value or "0").replace(",", "."))
    except ValueError as err:
        msg = f"#{name} is not a number"
        raise UltraStarError(msg) from err
    if not low <= number <= high:  # also false for nan
        msg = f"#{name} is out of range"
        raise UltraStarError(msg)
    return number


def _beats(value: str, what: str) -> int:
    number = int(value)
    if abs(number) > MAX_BEAT:
        msg = f"a {what} is out of range"
        raise UltraStarError(msg)
    return number


@dataclass
class _Reader:
    beat_seconds: float
    gap: float
    relative: bool
    max_notes: int
    part: int = 1
    duet: bool = False
    offsets: dict[int, int] = field(default_factory=lambda: {1: 0, 2: 0})
    lines: dict[int, int] = field(default_factory=lambda: {1: 0, 2: 0})
    notes: list[UltraStarNote] = field(default_factory=list)

    def seconds(self, beat: int) -> float:
        return self.gap + beat * self.beat_seconds

    def note(self, match: re.Match[str]) -> None:
        kind, start, length, pitch, text = match.groups()
        if len(self.notes) >= self.max_notes:
            msg = f"more than {self.max_notes} notes"
            raise UltraStarError(msg)
        if len(text or "") > MAX_SYLLABLE:
            msg = f"a syllable is longer than {MAX_SYLLABLE} characters"
            raise UltraStarError(msg)
        beat = _beats(start, "note start") + self.offsets[self.part]
        beats = _beats(length, "note length")
        midi = C4 + _beats(pitch, "pitch")
        if beat < 0 or beats < 0 or not 0 <= midi <= 127:
            msg = "a note starts before the audio, has a negative length or sits outside the piano's range"
            raise UltraStarError(msg)
        long = max(1, beats)  # a note of no length still sounds for a beat
        if self.seconds(beat + long) > MAX_SECONDS:
            msg = f"the song is longer than {MAX_SECONDS // 3600} hours"
            raise UltraStarError(msg)
        self.notes.append(
            UltraStarNote(
                start=self.seconds(beat),
                duration=long * self.beat_seconds,
                pitch=midi,
                text=text or "",
                part=self.part,
                golden=kind in "*G",
                freestyle=kind == "F",
                rap=kind in "RG",
                line=self.lines[self.part],
            )
        )

    def line_break(self, match: re.Match[str]) -> None:
        first, second = match.groups()
        if self.relative:
            self.offsets[self.part] += _beats(second or first, "line offset")
        self.lines[self.part] += 1


def _tag(tags: dict[str, str], *names: str) -> str | None:
    return next((tags[name] for name in names if tags.get(name)), None)


def _split(text: str) -> tuple[dict[str, str], list[str]]:
    """The header tags (names in upper case) and the lines of the song up to its end line."""
    tags: dict[str, str] = {}
    body: list[str] = []
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        if line.startswith("#"):
            key, colon, value = line[1:].partition(":")
            if colon:
                tags[key.strip().upper()] = value.strip()[:MAX_TAG]
        elif line.strip() == "E":
            break
        else:
            body.append(line)
    return tags, body


def parse_ultrastar(data: bytes, *, max_bytes: int = MAX_BYTES, max_notes: int = MAX_NOTES) -> UltraStarSong:
    """The song in an UltraStar file; ``UltraStarError`` for anything that is not one or goes beyond the caps."""
    if len(data) > max_bytes:
        msg = f"the file is larger than {max_bytes:,} bytes"
        raise UltraStarError(msg)
    text = _decode(data)
    if "\x00" in text:
        msg = "the file holds binary data"
        raise UltraStarError(msg)
    tags, body = _split(text)
    if not tags.get("TITLE"):
        msg = "the file has no #TITLE"
        raise UltraStarError(msg)
    bpm = _number(tags.get("BPM"), "BPM", low=0.001, high=MAX_BPM) if "BPM" in tags else 0.0
    if not bpm:
        msg = "the file has no #BPM"
        raise UltraStarError(msg)
    gap = _number(tags.get("GAP"), "GAP", low=-MAX_GAP_MS, high=MAX_GAP_MS)
    reader = _Reader(
        beat_seconds=60 / (bpm * 4), gap=gap / 1000, relative=tags.get("RELATIVE", "").upper() == "YES", max_notes=max_notes
    )
    for line in body:
        _read_line(reader, line)
    if not reader.notes:
        msg = "the file has no notes"
        raise UltraStarError(msg)
    return UltraStarSong(
        title=tags["TITLE"],
        artist=tags.get("ARTIST") or None,
        audio=_tag(tags, "AUDIO", "MP3"),
        bpm=bpm,
        gap=gap,
        video=tags.get("VIDEO") or None,
        cover=tags.get("COVER") or None,
        language=tags.get("LANGUAGE") or None,
        version=tags.get("VERSION") or None,
        relative=reader.relative,
        duet=reader.duet,
        notes=reader.notes,
    )


def _read_line(reader: _Reader, line: str) -> None:
    if (note := _NOTE.match(line)) is not None:
        reader.note(note)
    elif (brk := _BREAK.match(line)) is not None:
        reader.line_break(brk)
    elif (part := _PART.match(line)) is not None:
        reader.part = int(part.group(1))
        reader.duet = reader.duet or reader.part == 2
    elif line.startswith(("P", "-", ":", "*")) or _UNKNOWN_NOTE.match(line):
        msg = f"a line is not a note, a break or a part: {line[:20]!r}"
        raise UltraStarError(msg)


def export_ultrastar(
    *,
    title: str,
    artist: str | None,
    audio: str,
    cover: str | None,
    lyrics: TimedLyrics,
    notes: Sequence[MelodyNote],
    offset: float = 0.0,
) -> str:
    """The song as an UltraStar file (stub: written by the next commit)."""
    del title, artist, audio, cover, lyrics, notes, offset
    return ""
