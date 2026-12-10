"""
Online lookups that fill gaps in your own music files: timed lyrics from LRCLIB, and cover art from the Cover Art
Archive for the MusicBrainz release a recording is on.

LRC timings follow one recording, so a lyrics record is trusted when its length is within ``EXACT_SECONDS`` of the
file's ("synced") or within ``APPROX_SECONDS`` ("approx": usable, but an intro or outro may shift it). MusicBrainz asks
for at most one request a second and a User-Agent that names the application (by default nobody else: set
ENRICH_USER_AGENT to add a contact); both are honoured here. Every fetch goes through ``safe_get``: allow-listed hosts
only, capped redirects, size and time. Any network trouble simply means nothing was found.
"""

import asyncio
import os
import re
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
import yaml

from shared.json_types import JSONObject, JSONValue
from shared.utils.logger import logger

LRCLIB_URL = "https://lrclib.net/api/search"
MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2/recording"
COVER_URL = "https://coverartarchive.org/release/{release}/front-250"
EXACT_SECONDS = 3.0
APPROX_SECONDS = 20.0
MIN_SCORE = 90  # MusicBrainz search score (0-100) a recording needs
MAX_RELEASES = 4  # releases tried for a cover, per lookup
TIMEOUT = httpx.Timeout(15.0)
MAX_REDIRECTS = 3
MAX_BODY_BYTES = 5 * 1024 * 1024  # largest answer read, any lookup
DEADLINE_SECONDS = 30.0  # for one safe_get, redirects and body included
# Hosts the server may fetch from; a name also covers its subdomains (the Cover Art Archive redirects to archive.org).
ALLOWED_HOSTS = ("lrclib.net", "musicbrainz.org", "coverartarchive.org", "archive.org", "acoustid.org")
SWITCHED_OFF = "Online lookups are switched off (ENRICH_ONLINE=0)"  # what a route answers (503) then
MAX_RETRY_WAIT = 5.0  # seconds; longer Retry-After asks are capped

Fit = Literal["synced", "approx"]


class Refusal(StrEnum):
    SCHEME = "not https, or credentials in the URL"
    PORT = "port other than 443"
    HOST = "host not on the allow-list"
    REDIRECTS = "too many redirects"
    SIZE = "answer over the size cap"
    TIME = "answer not finished in time"


class OutboundBlocked(httpx.HTTPError):
    """An outbound fetch the rules refuse: a host off the allow-list, a private address, too many redirects."""

    def __init__(self, reason: Refusal, host: str = "") -> None:
        super().__init__(f"outbound fetch refused ({reason.value}): {host}")
        self.reason = reason


def _check_url(url: str) -> None:
    """Refuse anything but https on an allow-listed host (no credentials in the URL, no odd port)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username is not None or parts.password is not None:
        raise OutboundBlocked(Refusal.SCHEME, host)
    try:
        port = parts.port
    except ValueError as err:
        raise OutboundBlocked(Refusal.PORT, host) from err
    if port not in (None, 443):
        raise OutboundBlocked(Refusal.PORT, host)
    if not any(host == name or host.endswith("." + name) for name in ALLOWED_HOSTS):
        raise OutboundBlocked(Refusal.HOST, host)


async def _read_capped(response: httpx.Response, host: str) -> httpx.Response:
    """The response with its body read, up to ``MAX_BODY_BYTES`` (counted after decompression)."""
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise OutboundBlocked(Refusal.SIZE, host)
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise OutboundBlocked(Refusal.SIZE, host)
    headers = [(k, v) for k, v in response.headers.multi_items() if k.lower() not in ("content-encoding", "content-length")]
    return httpx.Response(response.status_code, headers=headers, content=bytes(body), request=response.request)


async def _get_following(client: httpx.AsyncClient, url: str, params: dict[str, str] | None) -> httpx.Response:
    for _ in range(MAX_REDIRECTS + 1):
        _check_url(url)
        async with client.stream(
            "GET", url, params=params, headers={"User-Agent": user_agent()}, timeout=TIMEOUT, follow_redirects=False
        ) as response:
            location = response.headers.get("location")
            if not response.is_redirect or not location:
                return await _read_capped(response, response.url.host)
            url, params = urljoin(str(response.url), location), None
    raise OutboundBlocked(Refusal.REDIRECTS, url)


async def safe_get(client: httpx.AsyncClient, url: str, params: dict[str, str] | None = None) -> httpx.Response:
    """GET one allow-listed URL, read in full but never more than ``MAX_BODY_BYTES`` and never for longer than
    ``DEADLINE_SECONDS`` (all hops together). Redirects are followed here, not by the client: at most
    ``MAX_REDIRECTS``, and each hop must pass the same checks as the first URL, so a third party's redirect cannot
    lead to a private address."""
    try:
        async with asyncio.timeout(DEADLINE_SECONDS):
            return await _get_following(client, url, params)
    except TimeoutError as err:
        raise OutboundBlocked(Refusal.TIME, url) from err


def user_agent() -> str:
    return os.getenv("ENRICH_USER_AGENT") or "karaoke-game/0.1 (self-hosted karaoke app)"


def _fit(found: float | None, wanted: float | None) -> Fit | None:
    if found is None or wanted is None:
        return "approx"
    off = abs(found - wanted)
    if off <= EXACT_SECONDS:
        return "synced"
    if off <= APPROX_SECONDS:
        return "approx"
    return None


@dataclass(frozen=True)
class TimedWord:
    text: str
    start: float
    duration: float


@dataclass(frozen=True)
class TimedLine:
    text: str
    start: float
    duration: float
    words: tuple[TimedWord, ...]


@dataclass(frozen=True)
class LyricsFound:
    kind: Literal["synced", "plain"]
    fit: Fit
    text: str
    artist: str
    title: str
    duration: float | None
    word_lines: tuple[TimedLine, ...] = ()  # LRCLIB's word timings (hasWordSync); empty: line timing only
    record_id: int | None = None


@dataclass(frozen=True)
class ArtFound:
    data: bytes
    mime: str
    release_id: str


def _retry_after(response: httpx.Response) -> float:
    try:
        return max(0.0, float(response.headers.get("retry-after", "2")))
    except ValueError:
        return 2.0


def _host(url: str) -> str:
    """The host of ``url``: what a lookup log says, never the path or the query (they hold a song title)."""
    return urlsplit(url).hostname or "?"


def _throttled(status: int) -> bool:
    return status == 429 or status >= 500


class LookupFailedError(Exception):
    """The request itself failed (timeout, connection error, 429, 5xx): LRCLIB's answer is unknown, not "no match"."""

    def __init__(self, *, throttled: bool = False) -> None:
        super().__init__()
        self.throttled = throttled  # the service asked for fewer requests (429, 5xx): everything for it should wait


async def get_json_or_fail(client: httpx.AsyncClient, url: str, params: dict[str, str]) -> JSONValue:
    """The JSON answer; None when the server says there is nothing (404), ``LookupFailedError`` when the request failed.
    A 429 (LRCLIB) or 503 (MusicBrainz) is tried once more after the Retry-After wait, unless it asks for longer than
    ``MAX_RETRY_WAIT``: then the lookup gives up rather than come back early."""
    host = _host(url)
    for attempt in (1, 2):
        try:
            response = await safe_get(client, url, params)
        except httpx.HTTPError as err:
            logger.info("lookup at %s failed (%s)", host, type(err).__name__)
            raise LookupFailedError from err
        if response.status_code not in (429, 503) or attempt == 2:
            break
        wait = _retry_after(response)
        if wait > MAX_RETRY_WAIT:
            logger.info("lookup at %s: asked to wait %.0f s, giving up", host, wait)
            raise LookupFailedError(throttled=True)
        await asyncio.sleep(wait)
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        logger.info("lookup at %s answered %s", host, response.status_code)
        raise LookupFailedError(throttled=_throttled(response.status_code))
    try:
        data: JSONValue = response.json()
    except ValueError as err:
        raise LookupFailedError from err
    return data


def objects(value: JSONValue) -> list[JSONObject]:
    """The objects in a JSON list (anything else in it, or a value that is not a list, gives none)."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def is_number(value: JSONValue) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def number(value: JSONValue, default: float = 0.0) -> float:
    return float(value) if isinstance(value, int | float) and is_number(value) else default


MIN_DURATION = 0.05  # seconds: the shortest duration of a timed word or line
DEFAULT_WORD = 0.4  # seconds: a last word whose line has no end time


def _millis(value: JSONValue) -> float | None:
    return number(value) / 1000 if is_number(value) else None


def parse_lyricsfile(document: str) -> tuple[TimedLine, ...]:
    """The word-timed lines of an LRCLIB ``lyricsfile`` (YAML: ``lines[].words[]`` with ``start_ms``), else none.

    A word lasts until the next one starts; the last one until its line ends. Lines with no timed words, and a
    document that is not the expected shape, are skipped (the caller then keeps the line timing).
    """
    try:
        data: JSONValue = yaml.safe_load(document)
    except yaml.YAMLError:
        return ()
    if not isinstance(data, dict):
        return ()
    out: list[TimedLine] = []
    for line in objects(data.get("lines")):
        starts = [(str(w.get("text", "")).strip(), _millis(w.get("start_ms"))) for w in objects(line.get("words"))]
        timed = [(text, start) for text, start in starts if text and start is not None]
        if not timed:
            continue
        line_start = _millis(line.get("start_ms"))
        line_end = _millis(line.get("end_ms"))
        first = timed[0][1] if line_start is None else line_start
        words: list[TimedWord] = []
        for i, (text, start) in enumerate(timed):
            nxt = timed[i + 1][1] if i + 1 < len(timed) else line_end
            span = nxt - start if nxt is not None else DEFAULT_WORD
            words.append(TimedWord(text, start, max(MIN_DURATION, span)))
        last = words[-1]
        end = max(line_end if line_end is not None else 0.0, last.start + last.duration)
        text = str(line.get("text") or " ".join(w.text for w in words)).strip()
        out.append(TimedLine(text, first, end - first, tuple(words)))
    return tuple(sorted(out, key=lambda line: line.start))


_ANY_TAG = re.compile(r"\[[^\]]*\]")


def plain_lines(text: str) -> list[str]:
    """The words of lyrics as lines, with any LRC stamps and tags removed and blank lines dropped."""
    return [line for raw in text.splitlines() if (line := _ANY_TAG.sub("", raw).strip())]


async def find_lyrics(client: httpx.AsyncClient, artist: str | None, title: str, duration: float | None) -> LyricsFound | None:
    """The best LRCLIB record for a song: timed if one fits its length, else plain, else None (also if the request failed)."""
    try:
        return await find_lyrics_or_fail(client, artist, title, duration)
    except LookupFailedError:
        return None


async def find_lyrics_or_fail(
    client: httpx.AsyncClient, artist: str | None, title: str, duration: float | None
) -> LyricsFound | None:
    """Like ``find_lyrics``, but a failed request raises ``LookupFailedError`` instead of looking like a miss."""
    params = {"track_name": title}
    if artist:
        params["artist_name"] = artist
    records = await get_json_or_fail(client, LRCLIB_URL, params)
    if not isinstance(records, list):
        return None

    def length(record: JSONObject) -> float | None:
        value = record.get("duration")
        return float(value) if isinstance(value, int | float) else None

    def distance(record: JSONObject) -> float:
        found = length(record)
        return abs(found - duration) if found is not None and duration is not None else 0.0

    kinds: tuple[tuple[Literal["synced", "plain"], str], ...] = (("synced", "syncedLyrics"), ("plain", "plainLyrics"))
    for kind, field in kinds:
        usable = [r for r in records if isinstance(r, dict) and r.get(field)]
        fitting = [(record, fit) for record in sorted(usable, key=distance) if (fit := _fit(length(record), duration))]
        if not fitting:
            continue
        # a record that fits as well as the closest one but has word timing is better; the rest stay by distance
        best = fitting[0][1]
        chosen, chosen_fit = fitting[0][0], best
        words: tuple[TimedLine, ...] = ()
        for record, fit in fitting:
            if fit != best or record.get("hasWordSync") is not True:
                continue
            if found := parse_lyricsfile(str(record.get("lyricsfile") or "")):
                chosen, chosen_fit, words = record, fit, found
                break
        record, fit = chosen, chosen_fit
        record_id = record.get("id")
        return LyricsFound(
            kind=kind,
            fit=fit,
            text=str(record[field]),
            artist=str(record.get("artistName") or artist or ""),
            title=str(record.get("trackName") or title),
            duration=length(record),
            word_lines=words,
            record_id=record_id if isinstance(record_id, int) and not isinstance(record_id, bool) else None,
        )
    return None


@dataclass(frozen=True)
class ReleaseFound:
    """What MusicBrainz and the Cover Art Archive have for the release a recording is on."""

    album: str | None
    art: ArtFound | None


class RateLimiter:
    """At most one call per ``interval`` seconds, across everything that shares the limiter."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if now < self._next:
                await asyncio.sleep(self._next - now)
            self._next = max(now, self._next) + self.interval


_LUCENE_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')


def lucene_phrase(text: str) -> str:
    """A quoted phrase for MusicBrainz's search syntax."""
    return f'"{_LUCENE_SPECIAL.sub(r"\\\1", text)}"'


async def _release_cover(client: httpx.AsyncClient, releases: list[str]) -> ArtFound | None:
    """The front cover of the first release that has one; ``LookupFailedError`` when none was found and a request failed."""
    failed: LookupFailedError | None = None
    for release in releases[:MAX_RELEASES]:
        try:
            response = await safe_get(client, COVER_URL.format(release=release))
        except httpx.HTTPError as err:
            logger.info("cover lookup failed (%s)", type(err).__name__)
            failed = failed or LookupFailedError()
            continue
        mime = response.headers.get("content-type", "").split(";")[0].strip()
        if response.status_code == 200 and mime.startswith("image/"):
            return ArtFound(data=response.content, mime=mime, release_id=release)
        if _throttled(response.status_code):
            failed = LookupFailedError(throttled=True)
    if failed:
        raise failed
    return None


async def find_release_or_fail(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    artist: str | None,
    title: str,
    album: str | None,
    duration: float | None,
) -> ReleaseFound:
    """The album and front cover of a release the recording is on (the tagged album's first). A failed request raises
    ``LookupFailedError``: it is not the same as nothing found."""
    nothing = ReleaseFound(None, None)
    if not artist or duration is None:
        return nothing  # too many songs share a title, and the length is how a match is checked
    query = f"recording:{lucene_phrase(title)} AND artist:{lucene_phrase(artist)}"
    if album:
        query += f" AND release:{lucene_phrase(album)}"
    await limiter.wait()
    data = await get_json_or_fail(client, MUSICBRAINZ_URL, {"query": query, "fmt": "json", "limit": "5"})
    recordings = objects(data.get("recordings")) if isinstance(data, dict) else []
    releases: dict[str, str] = {}  # release id -> title, best recording first
    for rec in sorted(recordings, key=lambda r: -number(r.get("score"))):
        if number(rec.get("score")) < MIN_SCORE:
            continue
        length_ms = rec.get("length")
        if isinstance(length_ms, int) and _fit(length_ms / 1000, duration) is None:
            continue
        candidates = objects(rec.get("releases"))
        if album:
            candidates = sorted(candidates, key=lambda r: str(r.get("title", "")).casefold() != album.casefold())
        for r in candidates:
            if r.get("id"):
                releases.setdefault(str(r["id"]), str(r.get("title") or ""))
    first = next(iter(releases.values()), "")
    return ReleaseFound(first or None, await _release_cover(client, list(releases)))


async def find_cover(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    artist: str | None,
    title: str,
    album: str | None,
    duration: float | None,
) -> ArtFound | None:
    """Front cover of a release the recording is on, or None (also when a request failed)."""
    try:
        return (await find_release_or_fail(client, limiter, artist, title, album, duration)).art
    except LookupFailedError:
        return None


# One limiter for each service, shared by every lookup in the process.
MUSICBRAINZ = RateLimiter(1.1)  # MusicBrainz asks for at most one request a second
ACOUSTID = RateLimiter(0.34)  # AcoustID allows at most 3 requests a second
LRCLIB = RateLimiter(1.1)  # a courtesy: LRCLIB has no published limit
