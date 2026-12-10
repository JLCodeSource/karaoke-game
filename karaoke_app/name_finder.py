"""Finding the real title and artist of a song whose tags hold a placeholder (see placeholder_names.py)."""

import asyncio
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from deps import get_lookup_client
from lookups import (
    APPROX_SECONDS,
    EXACT_SECONDS,
    MUSICBRAINZ_URL,
    RateLimiter,
    get_json_or_fail,
    is_number,
    number,
    objects,
)
from placeholder_names import is_placeholder_artist, is_placeholder_title
from settings import get_settings
from shared.json_types import JSONObject, JSONValue
from shared.utils.logger import logger

Source = Literal["cue", "playlist", "folder", "fingerprint"]


@dataclass(frozen=True)
class Candidate:
    title: str
    artist: str
    source: Source
    score: float  # 0..1: how sure the source is, before the length is compared
    length: float | None = None  # seconds, when the source knows the recording's length
    recording_id: str | None = None


@dataclass(frozen=True)
class Sibling:
    """Another audio file in the same folder, as its tags read."""

    filename: str
    title: str | None
    artist: str | None
    album: str | None


@dataclass(frozen=True)
class NameItem:
    """A song to name: what its tags say, where it sits, and the cue and playlist texts of its folder."""

    filename: str
    title: str | None
    artist: str | None
    album: str | None
    duration: float | None
    folder_name: str = ""
    siblings: tuple[Sibling, ...] = ()
    playlists: tuple[tuple[str, str], ...] = ()  # (file name, text) of each .cue, .m3u and .m3u8 beside it


@dataclass(frozen=True)
class CueTrack:
    number: int
    title: str
    performer: str | None


@dataclass(frozen=True)
class PlaylistEntry:
    filename: str  # the last part of the entry's path
    title: str | None
    artist: str | None
    length: float | None = None  # seconds, from the entry's EXTINF line


_QUOTED = re.compile(r'^"(.*)"')
_TRACK_LINE = re.compile(r"^TRACK\s+(\d+)", re.IGNORECASE)
_EXTINF = re.compile(r"^#EXTINF:\s*(-?\d+(?:\.\d+)?)\s*,(.*)$", re.IGNORECASE)
_NUMBER_IN_NAME = re.compile(r"track\s*0*(\d+)|^0*(\d+)", re.IGNORECASE)
ACOUSTID_URL = "https://api.acoustid.org/v2/lookup"
MUSICBRAINZ_RECORDING_URL = MUSICBRAINZ_URL + "/{id}"
ACOUSTID_INTERVAL = 0.34  # AcoustID allows at most 3 requests a second
MUSICBRAINZ_INTERVAL = 1.1  # MusicBrainz at most 1
FPCALC_SECONDS = 60.0
MIN_FINGERPRINT_SCORE = 0.6  # AcoustID's match score (0-1) a recording needs to be offered
MAX_RESULTS = 3  # AcoustID results read, best first
MAX_RECORDINGS = 3  # recordings read per result
MAX_LOOKUPS = 6  # MusicBrainz lookups for one song
_RECORDING_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
MAX_PLAYLIST_BYTES = 256 * 1024  # a cue sheet or playlist larger than this is not read
CUE_SCORE = 0.9
PLAYLIST_SCORE = 0.85
FOLDER_SCORE = 0.5
APPROX_FACTOR = 0.85  # a length a few seconds off
MISMATCH_FACTOR = 0.5  # a length that does not fit


def _value(rest: str) -> str:
    rest = rest.strip()
    quoted = _QUOTED.match(rest)
    return (quoted.group(1) if quoted else rest).strip()


def parse_cue(text: str) -> list[CueTrack]:
    """The tracks of a cue sheet; a track with no PERFORMER takes the sheet's."""
    sheet_performer: str | None = None
    tracks: list[CueTrack] = []
    number: int | None = None
    title = ""
    performer: str | None = None

    def close() -> None:
        if number is not None and title:
            tracks.append(CueTrack(number, title, performer or sheet_performer))

    for raw in text.splitlines():
        line = raw.strip()
        if track := _TRACK_LINE.match(line):
            close()
            number, title, performer = int(track.group(1)), "", None
        elif line.upper().startswith("TITLE ") and number is not None:
            title = _value(line[6:])
        elif line.upper().startswith("PERFORMER "):
            if number is None:
                sheet_performer = _value(line[10:])
            else:
                performer = _value(line[10:])
    close()
    return tracks


def parse_playlist(text: str) -> list[PlaylistEntry]:
    """The entries of an M3U playlist, with the artist, title and length of the EXTINF line before each."""
    entries: list[PlaylistEntry] = []
    pending: tuple[float, str | None, str | None] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if extinf := _EXTINF.match(line):
            name = extinf.group(2).strip()
            artist, _, title = name.partition(" - ")
            pending = (float(extinf.group(1)), (artist.strip() or None) if title else None, (title or name).strip() or None)
        elif not line.startswith("#"):
            filename = re.split(r"[\\/]", line)[-1]
            length, artist, title = pending if pending else (None, None, None)
            entries.append(PlaylistEntry(filename, title, artist, length if length is not None and length > 0 else None))
            pending = None
    return entries


def _track_number(item: NameItem) -> int | None:
    for name in (item.title or "", item.filename.rsplit(".", 1)[0]):
        if found := _NUMBER_IN_NAME.search(name):
            return int(found.group(1) or found.group(2))
    return None


def _known_artist(item: NameItem) -> str | None:
    """An artist for a candidate whose source gives none: the file's own, else the one most of its folder shares."""
    if item.artist and not is_placeholder_artist(item.artist):
        return item.artist
    artists = Counter(s.artist for s in item.siblings if s.artist and not is_placeholder_artist(s.artist))
    if artists:
        artist, count = artists.most_common(1)[0]
        if count * 2 > len(item.siblings):
            return artist
    return None


def _from_cue(item: NameItem, text: str) -> list[Candidate]:
    number = _track_number(item)
    if number is None:
        return []
    return [
        Candidate(track.title, artist, "cue", CUE_SCORE)
        for track in parse_cue(text)
        if track.number == number and (artist := track.performer or _known_artist(item))
    ]


def _from_m3u(item: NameItem, text: str) -> list[Candidate]:
    return [
        Candidate(entry.title, artist, "playlist", PLAYLIST_SCORE, entry.length)
        for entry in parse_playlist(text)
        if entry.title and entry.filename.casefold() == item.filename.casefold()
        if (artist := entry.artist or _known_artist(item))
    ]


def _from_playlists(item: NameItem) -> list[Candidate]:
    found: list[Candidate] = []
    for name, text in item.playlists:
        found += _from_cue(item, text) if name.lower().endswith(".cue") else _from_m3u(item, text)
    return found


def _from_folder(item: NameItem) -> list[Candidate]:
    """For a real title with no real artist: the artist most of the folder shares, else the one in "Artist - Album"."""
    if is_placeholder_title(item.title) or not is_placeholder_artist(item.artist):
        return []
    artist = _known_artist(item)
    if artist is None and " - " in item.folder_name:
        artist = item.folder_name.split(" - ", 1)[0].strip() or None
    if artist is None or is_placeholder_artist(artist):
        return []
    return [Candidate(item.title or "", artist, "folder", FOLDER_SCORE)]


def context_candidates(item: NameItem) -> list[Candidate]:
    """Names from what sits around the file (cue sheets, playlists, the other files' tags, the folder's name), ranked."""
    return rank_candidates(_from_playlists(item) + _from_folder(item), item.duration)


def _length_factor(length: float | None, duration: float | None) -> float:
    if length is None or duration is None:
        return 1.0
    off = abs(length - duration)
    if off <= EXACT_SECONDS:
        return 1.0
    return APPROX_FACTOR if off <= APPROX_SECONDS else MISMATCH_FACTOR


def rank_candidates(candidates: list[Candidate], duration: float | None) -> list[Candidate]:
    """Best first by score times how well the length fits; one entry per title and artist (its best)."""
    best: dict[tuple[str, str], tuple[float, Candidate]] = {}
    for candidate in candidates:
        value = candidate.score * _length_factor(candidate.length, duration)
        key = (candidate.title.casefold(), candidate.artist.casefold())
        if key not in best or value > best[key][0]:
            best[key] = (value, candidate)
    return [c for _, c in sorted(best.values(), key=lambda pair: -pair[0])]


@dataclass(frozen=True)
class Limiters:
    acoustid: RateLimiter
    musicbrainz: RateLimiter


@dataclass(frozen=True)
class Fingerprint:
    duration: int  # whole seconds, as AcoustID wants it
    fingerprint: str


async def fingerprint_file(path: Path, binary: str = "fpcalc") -> Fingerprint | None:
    """The Chromaprint fingerprint of an audio file (``fpcalc``, in the image); None if it cannot be made."""
    try:
        process = await asyncio.create_subprocess_exec(
            binary, "-json", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        async with asyncio.timeout(FPCALC_SECONDS):
            out, _ = await process.communicate()
    except (OSError, TimeoutError) as err:
        logger.info("fingerprint not made (%s)", type(err).__name__)  # no path: it names a song
        return None
    if process.returncode != 0:
        logger.info("fpcalc exited with %s", process.returncode)
        return None
    try:
        data: JSONValue = json.loads(out)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("fingerprint"), str) or not is_number(data.get("duration")):
        return None
    return Fingerprint(round(number(data["duration"])), str(data["fingerprint"]))


def _artist_credit(recording: JSONObject) -> str:
    return "".join(f"{_text(c.get('name'))}{_text(c.get('joinphrase'))}" for c in objects(recording.get("artist-credit")))


def _text(value: JSONValue) -> str:
    return value if isinstance(value, str) else ""


async def _recording(client: httpx.AsyncClient, limiters: Limiters, recording_id: str) -> JSONObject | None:
    """One MusicBrainz recording with its artists; None if MusicBrainz does not know it (a failed request raises)."""
    await limiters.musicbrainz.wait()
    url = MUSICBRAINZ_RECORDING_URL.format(id=recording_id)
    data = await get_json_or_fail(client, url, {"inc": "artists", "fmt": "json"})
    return data if isinstance(data, dict) else None


async def find_fingerprint_candidates(
    client: httpx.AsyncClient, limiters: Limiters, key: str, fingerprint: Fingerprint, duration: float | None
) -> list[Candidate]:
    """Names for a fingerprint: AcoustID's matches above ``MIN_FINGERPRINT_SCORE``, each recording resolved at
    MusicBrainz. A request that fails raises ``LookupFailedError``: that is not the same as nothing found."""
    await limiters.acoustid.wait()
    data = await get_json_or_fail(
        client,
        ACOUSTID_URL,
        {"client": key, "duration": str(fingerprint.duration), "fingerprint": fingerprint.fingerprint, "meta": "recordingids"},
    )
    results = objects(data.get("results")) if isinstance(data, dict) else []
    scores: dict[str, float] = {}  # recording id -> best AcoustID score
    for result in sorted(results, key=lambda r: -number(r.get("score")))[:MAX_RESULTS]:
        score = number(result.get("score"))
        if score < MIN_FINGERPRINT_SCORE:
            continue
        for entry in objects(result.get("recordings"))[:MAX_RECORDINGS]:
            recording_id = entry.get("id")
            if isinstance(recording_id, str) and _RECORDING_ID.fullmatch(recording_id):
                scores.setdefault(recording_id, score)
    found: list[Candidate] = []
    for recording_id, score in list(scores.items())[:MAX_LOOKUPS]:
        recording = await _recording(client, limiters, recording_id)
        title, artist = (_text(recording.get("title")), _artist_credit(recording)) if recording else ("", "")
        if recording and title and artist:
            length_ms = recording.get("length")
            length = number(length_ms) / 1000 if is_number(length_ms) else None
            found.append(Candidate(title, artist, "fingerprint", score, length, recording_id))
    return rank_candidates(found, duration)


_limiters = Limiters(RateLimiter(ACOUSTID_INTERVAL), RateLimiter(MUSICBRAINZ_INTERVAL))


async def find_name_candidates(
    item: NameItem, audio: Path | None = None, client: httpx.AsyncClient | None = None
) -> list[Candidate]:
    """The best names for a song, best first: what sits around it, then (with ACOUSTID_KEY set, online lookups on and
    the audio file given) what its fingerprint matches. Raises ``LookupFailedError`` when an online request failed."""
    context = context_candidates(item)
    key = os.getenv("ACOUSTID_KEY", "").strip()
    if not key or audio is None or not get_settings().enrich_online:
        return context
    fingerprint = await fingerprint_file(audio)
    if fingerprint is None:
        return context
    online = await find_fingerprint_candidates(client or get_lookup_client(), _limiters, key, fingerprint, item.duration)
    return rank_candidates(context + online, item.duration)


def limiters() -> Limiters:
    """The limiters the finder asks AcoustID and MusicBrainz through."""
    return _limiters
