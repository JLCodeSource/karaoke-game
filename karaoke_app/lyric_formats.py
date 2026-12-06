"""
Karaoke lyric files read into the catalog's lines and word timings: lyrics.json, LRC (plain and enhanced, with
``<mm:ss.xx>`` word tags), TTML (Apple Music's ``<p>`` lines and ``<span begin end>`` words, ``itunes:timing`` Word or
Line) and ASS/SSA (``[Events]`` Dialogue lines with ``\\k``, ``\\kf``, ``\\K`` and ``\\ko`` syllable durations).

``parse_lyrics_file`` finds the format from the name and the content and returns ``ParsedLyrics``, or raises
``LyricFormatError`` saying why. Input is capped (size, lines, line length, times), and XML goes through defusedxml
with no DOCTYPE allowed, so entities never expand. Syllables written without a space between them join into one word.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as safe_fromstring

from lookups import MIN_DURATION, TimedLine, TimedWord
from shared.schemas.lyric_alignment import AlignedLine, WordTimedLyrics
from shared.schemas.song_package import LyricItem, parse_lyrics

MAX_BYTES = 1024 * 1024  # a file over this is refused (the upload caps are at least this big)
MAX_LINES = 20_000
MAX_LINE_CHARS = 2_000  # a line of an LRC or ASS file
MAX_SECONDS = 24 * 3600  # no time in a lyric file is later than this


class LyricFormatError(ValueError):
    """A lyric file that cannot be read; the message says why."""


@dataclass(frozen=True)
class ParsedLyrics:
    lines: tuple[LyricItem, ...]
    word_lines: tuple[TimedLine, ...]  # every line with its words, when the file times words; empty when it times lines only


@dataclass(frozen=True)
class _Piece:
    """A stretch of a line's text: timed (a syllable or word) or not (spaces, untimed text)."""

    text: str
    start: float | None = None
    end: float | None = None


RANGE_REASON = "a time in the file is too long or too late to be a song (over 24 hours)"
_LRC_STAMP_AT_START = re.compile(r"\[\d+:\d+")
_JSON_START = re.compile(r"^\s*[\[{]\s*[\[{\"\]}]")
_ASS_SECTION = re.compile(r"^\s*\[(?:script info|events|v4\+? styles)\]", re.IGNORECASE | re.MULTILINE)
_WORD_TAG = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>")
_LRC_STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
LAST_LINE = 4.0  # seconds: the last LRC line has no next stamp to end at
_EXTENSIONS = {".lrc": "lrc", ".ttml": "ttml", ".xml": "ttml", ".dfxp": "ttml", ".ass": "ass", ".ssa": "ass", ".json": "json"}


def _decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        msg = f"the file is too large (over {MAX_BYTES // 1024} KiB)"
        raise LyricFormatError(msg)
    if not data.strip():
        msg = "the file is empty"
        raise LyricFormatError(msg)
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as err:
        msg = "the file is not valid UTF-8 or UTF-16 text"
        raise LyricFormatError(msg) from err
    if "\x00" in text:
        msg = "the file contains NUL characters, so it is not text"
        raise LyricFormatError(msg)
    return text


def _kind(filename: str | None, text: str) -> str:
    """The format of a file: what its content shows, else what its extension says."""
    head = text.lstrip()
    if head.startswith("<"):
        return "ttml"
    if _ASS_SECTION.search(text):
        return "ass"
    if _JSON_START.match(text):
        return "json"
    if _LRC_STAMP_AT_START.search(text):
        return "lrc"
    kind = _EXTENSIONS.get(PurePosixPath(filename or "").suffix.lower())
    if kind is None:
        msg = "the file is not in a lyric format I know (LRC, TTML, ASS/SSA or lyrics.json)"
        raise LyricFormatError(msg)
    return kind


def _check_size(text: str, *, per_line: bool) -> None:
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        msg = f"the file has too many lines (over {MAX_LINES})"
        raise LyricFormatError(msg)
    if per_line and any(len(line) > MAX_LINE_CHARS for line in lines):
        msg = f"a line in the file is too long (over {MAX_LINE_CHARS} characters)"
        raise LyricFormatError(msg)


def _group(pieces: Sequence[_Piece], line_end: float) -> tuple[TimedWord, ...]:
    """Words from timed pieces: pieces with no space between them (syllables) form one word."""
    timed = [i for i, piece in enumerate(pieces) if piece.start is not None and piece.text.strip()]
    ends: dict[int, float] = {}
    for n, i in enumerate(timed):
        end = pieces[i].end
        following = pieces[timed[n + 1]].start if n + 1 < len(timed) else None
        ends[i] = end if end is not None else (following if following is not None else line_end)
    words: list[list[float | str]] = []  # [text, start, end]
    joined = False
    for i, piece in enumerate(pieces):
        stripped = piece.text.strip()
        if i in ends and piece.start is not None:
            if words and joined and not piece.text[0].isspace():
                words[-1][0] = f"{words[-1][0]}{stripped}"
                words[-1][2] = ends[i]
            else:
                words.append([stripped, piece.start, ends[i]])
        elif stripped and words and joined and not piece.text[0].isspace():
            words[-1][0] = f"{words[-1][0]}{stripped}"  # untimed text stuck to a word
        joined = not piece.text[-1:].isspace() if piece.text else joined
    return tuple(
        TimedWord(str(text), float(start), max(MIN_DURATION, round(float(end) - float(start), 3)))
        for text, start, end in words
    )


def _spread(text: str, start: float, duration: float) -> tuple[TimedWord, ...]:
    """The words of a line with no word timing, each given an equal share of the line."""
    parts = text.split()
    share = duration / len(parts) if parts else 0.0
    return tuple(
        TimedWord(part, round(start + n * share, 3), max(MIN_DURATION, round(share, 3))) for n, part in enumerate(parts)
    )


def _word_lines(lines: Sequence[LyricItem], pieces: Sequence[Sequence[_Piece]]) -> tuple[TimedLine, ...]:
    """Every line with its words, when any piece is timed; lines the file gives no word times to spread their words."""
    if not any(piece.start is not None and piece.text.strip() for line in pieces for piece in line):
        return ()
    out: list[TimedLine] = []
    for item, line_pieces in zip(lines, pieces, strict=True):
        words = _group(line_pieces, item.start + item.duration) or _spread(item.text, item.start, item.duration)
        last_end = words[-1].start + words[-1].duration
        out.append(TimedLine(item.text, item.start, max(item.duration, round(last_end - item.start, 3)), words))
    return tuple(out)


@dataclass(frozen=True)
class _Entry:
    text: str
    start: float
    end: float | None  # None: until the next line starts
    pieces: tuple[_Piece, ...]


def _assemble(entries: list[_Entry]) -> ParsedLyrics:
    """Lines (and word lines) from timed entries, in time order; a line with no end lasts until the next one starts."""
    ordered = sorted((entry for entry in entries if entry.text), key=lambda entry: entry.start)
    lines: list[LyricItem] = []
    for i, entry in enumerate(ordered):
        following = ordered[i + 1].start if i + 1 < len(ordered) else entry.start + LAST_LINE
        end = entry.end if entry.end is not None else following
        lines.append(LyricItem(text=entry.text, start=entry.start, duration=max(MIN_DURATION, round(end - entry.start, 3))))
    return ParsedLyrics(tuple(lines), _word_lines(lines, [entry.pieces for entry in ordered]))


def parse_lrc(text: str) -> tuple[LyricItem, ...]:
    """Timed lines of LRC text (``[mm:ss.xx]words``), each lasting until the next starts; none if it has no stamps."""
    stamped: list[tuple[float, str]] = []  # an empty line is an end marker: it stops the line before it
    for raw in text.splitlines():
        words = _LRC_STAMP.sub("", raw).strip()
        stamped.extend((int(minutes) * 60 + float(seconds), words) for minutes, seconds in _LRC_STAMP.findall(raw))
    stamped.sort(key=lambda pair: pair[0])
    lines: list[LyricItem] = []
    for i, (start, words) in enumerate(stamped):
        if words:
            end = stamped[i + 1][0] if i + 1 < len(stamped) else start + LAST_LINE
            lines.append(LyricItem(text=words, start=start, duration=max(MIN_DURATION, round(end - start, 3))))
    return tuple(lines)


def _lrc(text: str) -> ParsedLyrics:
    """Plain LRC, and enhanced LRC when lines carry ``<mm:ss.xx>`` word tags."""
    lines = parse_lrc(_WORD_TAG.sub("", text))
    if not _WORD_TAG.search(text):
        return ParsedLyrics(lines, ())
    stamped: list[tuple[float, str, list[_Piece]]] = []  # in the order parse_lrc sorts its stamps
    for raw in text.splitlines():
        stamps = [int(m) * 60 + float(s) for m, s in _LRC_STAMP.findall(raw)]
        body = _LRC_STAMP.sub("", raw)
        clean = _WORD_TAG.sub("", body).strip()
        for stamp in stamps:
            stamped.append((stamp, clean, _enhanced_pieces(body, stamp, stamp - stamps[0])))
    stamped.sort(key=lambda entry: entry[0])
    pieces = [entry[2] for entry in stamped if entry[1]]
    return ParsedLyrics(lines, _word_lines(lines, pieces))


def _enhanced_pieces(body: str, line_start: float, shift: float) -> list[_Piece]:
    """The pieces of one enhanced LRC line: text after each ``<mm:ss.xx>`` tag lasts until the next tag."""
    parts = _WORD_TAG.split(body)  # text, minutes, seconds, text, minutes, seconds, text, ...
    if len(parts) == 1:
        return [_Piece(parts[0])]
    tags = [int(parts[i]) * 60 + float(parts[i + 1]) + shift for i in range(1, len(parts), 3)]
    texts = [parts[i + 2] for i in range(1, len(parts), 3)]
    out: list[_Piece] = []
    if parts[0].strip():
        out.append(_Piece(parts[0], line_start, tags[0]))
    for n, text in enumerate(texts):
        out.append(_Piece(text, tags[n], tags[n + 1] if n + 1 < len(tags) else None))
    return out


_CLOCK = re.compile(r"^(\d{1,4}):(\d{1,2})(?::(\d{1,2}))?(?:[.,](\d{1,9}))?$")
_OFFSET = re.compile(r"^(\d{1,30}(?:\.\d{1,30})?)(h|m|s|ms)?$")
_UNITS = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001, None: 1.0}


def _ttml_time(value: str) -> float:
    """A TTML time expression: clock time (``1:23.456``, ``0:01:23.456``) or offset time (``12.5s``, ``1500ms``)."""
    value = value.strip()
    if clock := _CLOCK.match(value):
        first, second, third, fraction = clock.groups()
        parts = (0, int(first), int(second)) if third is None else (int(first), int(second), int(third))
        return parts[0] * 3600 + parts[1] * 60 + parts[2] + (float(f"0.{fraction}") if fraction else 0.0)
    if offset := _OFFSET.match(value):
        return float(offset.group(1)) * _UNITS[offset.group(2)]
    msg = "a TTML time is not one I can read"
    raise LyricFormatError(msg)


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _attribute(element: Element, name: str) -> str | None:
    return next((value for key, value in element.attrib.items() if _local(key) == name), None)


def _ttml_items(element: Element) -> Iterator[_Piece]:
    """The text of a line in order: untimed text, and spans that carry a begin time."""
    if element.text:
        yield _Piece(element.text)
    for child in element:
        name = _local(child.tag) if isinstance(child.tag, str) else ""
        begin = _attribute(child, "begin") if name == "span" else None
        if begin is not None and not any(_attribute(d, "begin") is not None for d in child.iter() if d is not child):
            end = _attribute(child, "end")
            yield _Piece("".join(child.itertext()), _ttml_time(begin), _ttml_time(end) if end is not None else None)
        elif name == "br":
            yield _Piece(" ")
        else:
            yield from _ttml_items(child)
        if child.tail:
            yield _Piece(child.tail)


def _ttml(text: str) -> ParsedLyrics:
    try:
        root = safe_fromstring(text, forbid_dtd=True)
    except DefusedXmlException as err:
        msg = "the XML has a DOCTYPE or entities, which are not allowed"
        raise LyricFormatError(msg) from err
    except (ParseError, ValueError) as err:
        msg = "the file is not valid XML"
        raise LyricFormatError(msg) from err
    entries: list[_Entry] = []
    for paragraph in root.iter():
        if not isinstance(paragraph.tag, str) or _local(paragraph.tag) != "p":
            continue
        if len(entries) >= MAX_LINES:
            msg = f"the file has too many lines (over {MAX_LINES})"
            raise LyricFormatError(msg)
        pieces = tuple(_ttml_items(paragraph))
        line = " ".join("".join(piece.text for piece in pieces).split())
        begin, end = _attribute(paragraph, "begin"), _attribute(paragraph, "end")
        timed = [piece.start for piece in pieces if piece.start is not None]
        start = _ttml_time(begin) if begin is not None else (timed[0] if timed else None)
        if start is not None and line:
            entries.append(_Entry(line, start, _ttml_time(end) if end is not None else None, pieces))
    return _assemble(entries)


_ASS_TIME = re.compile(r"^(\d{1,3}):(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?$")
_ASS_BLOCK = re.compile(r"\{([^}]*)\}")
_ASS_KARAOKE = re.compile(r"\\(?:kf|ko|k|K)(\d{1,9})")
_ASS_DRAWING = re.compile(r"\\p(\d+)")


def _ass_time(value: str) -> float:
    match = _ASS_TIME.match(value.strip())
    if match is None:
        msg = "an ASS time is not one I can read"
        raise LyricFormatError(msg)
    hours, minutes, seconds, fraction = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + (float(f"0.{fraction}") if fraction else 0.0)


def _ass_pieces(text: str, start: float) -> tuple[_Piece, ...]:
    """The text of a Dialogue line as pieces: each ``\\k`` block times the text after it (centiseconds); other override
    tags go, and so do drawings (text between ``\\p1`` and ``\\p0``)."""
    pieces: list[_Piece] = []
    timing: float | None = None
    cursor, drawing = start, False
    position = 0
    for block in [*_ASS_BLOCK.finditer(text), None]:
        raw = text[position : block.start() if block else len(text)]
        words = raw.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
        if block is not None:
            position = block.end()
        if not drawing and words:
            pieces.append(
                _Piece(words, cursor if timing is not None else None, cursor + timing if timing is not None else None)
            )
        cursor += timing or 0.0
        if block is not None:
            counts = _ASS_KARAOKE.findall(block.group(1))
            timing = int(counts[-1]) / 100 if counts else None
            if shapes := _ASS_DRAWING.findall(block.group(1)):
                drawing = int(shapes[-1]) > 0
    return tuple(pieces)


def _ass(text: str) -> ParsedLyrics:
    lines = text.splitlines()
    try:
        first = next(i for i, line in enumerate(lines) if line.strip().lower() == "[events]")
    except StopIteration:
        msg = "the file has no [Events] section"
        raise LyricFormatError(msg) from None
    columns: list[str] | None = None
    entries: list[_Entry] = []
    for raw in lines[first + 1 :]:
        line = raw.strip()
        lowered = line.lower()
        if line.startswith("["):
            break
        if lowered.startswith("format:"):
            columns = [column.strip().lower() for column in line[7:].split(",")]
            if not {"start", "end", "text"} <= set(columns):
                msg = "the [Events] Format line lacks Start, End or Text"
                raise LyricFormatError(msg)
        elif lowered.startswith("dialogue:"):
            if columns is None:
                msg = "a Dialogue line comes before the [Events] Format line"
                raise LyricFormatError(msg)
            fields = line[9:].lstrip().split(",", len(columns) - 1)
            if len(fields) < len(columns):
                continue
            by_name = dict(zip(columns, fields, strict=True))
            start = _ass_time(by_name["start"])
            pieces = _ass_pieces(by_name["text"], start)
            entries.append(
                _Entry(" ".join("".join(piece.text for piece in pieces).split()), start, _ass_time(by_name["end"]), pieces)
            )
    return _assemble(entries)


def _json(data: bytes) -> ParsedLyrics:
    try:
        return ParsedLyrics(tuple(parse_lyrics(data)), ())
    except ValueError as err:  # LyricsError, a JSON error, or bytes that are not text: its text stays in the log
        msg = "the lyrics are not a valid lyrics.json"
        raise LyricFormatError(msg) from err


def _checked(parsed: ParsedLyrics) -> ParsedLyrics:
    if not parsed.lines:
        msg = "the file has no timed lines"
        raise LyricFormatError(msg)
    times = [t for item in parsed.lines for t in (item.start, item.duration)]
    times += [t for line in parsed.word_lines for t in (line.start, line.duration)]
    times += [t for line in parsed.word_lines for word in line.words for t in (word.start, word.duration)]
    if not all(0 <= t <= MAX_SECONDS for t in times):  # also false for nan
        raise LyricFormatError(RANGE_REASON)
    return parsed


def _is_json(filename: str | None, data: bytes) -> bool:
    """A lyrics.json by its first characters, or by a .json name when the content is not XML or an LRC tag."""
    if _JSON_START.match(data[:64].decode("utf-8", "ignore").lstrip("\ufeff")):
        return True
    return PurePosixPath(filename or "").suffix.lower() == ".json" and not data.lstrip().startswith((b"<", b"["))


def parse_lyrics_file(filename: str | None, data: bytes) -> ParsedLyrics:
    """Lines (and word timing, when the file has it) of a lyric file; ``LyricFormatError`` says why when it cannot be read.

    The format comes from the content (an XML root, an ASS section, JSON, LRC stamps) and, failing that, the extension.
    """
    if _is_json(filename, data):
        return _json(data)
    text = _decode(data)
    kind = _kind(filename, text)
    if kind == "json":
        return _json(data)
    _check_size(text, per_line=kind != "ttml")
    parsers = {"lrc": _lrc, "ttml": _ttml, "ass": _ass}
    try:
        return _checked(parsers[kind](text))
    except OverflowError as err:
        raise LyricFormatError(RANGE_REASON) from err
    except LyricFormatError:
        raise
    except ValueError as err:
        msg = "the file has a value that is not valid"
        raise LyricFormatError(msg) from err


def aligned_lines(lines: Iterable[TimedLine]) -> list[AlignedLine]:
    """Word-timed lines as the stored shape."""
    return [
        AlignedLine(
            text=line.text,
            start=line.start,
            duration=line.duration,
            words=[LyricItem(text=w.text, start=w.start, duration=w.duration) for w in line.words],
        )
        for line in lines
    ]


def file_word_timing(parsed: ParsedLyrics) -> WordTimedLyrics | None:
    """The word timing of a file as the stored shape, tagged as the file's own (None when it times lines only)."""
    return WordTimedLyrics(lines=aligned_lines(parsed.word_lines), source="file") if parsed.word_lines else None
