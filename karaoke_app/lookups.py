"""
Online lookups that fill gaps in your own music files: timed lyrics from LRCLIB, and cover art from the Cover Art
Archive for the MusicBrainz release a recording is on.

LRC timings follow one recording, so a lyrics record is trusted when its length is within ``EXACT_SECONDS`` of the
file's ("synced") or within ``APPROX_SECONDS`` ("approx": usable, but an intro or outro may shift it). MusicBrainz asks
for at most one request a second and a User-Agent that names the application; both are honoured here. Any network
trouble simply means nothing was found.
"""

import asyncio
import contextlib
import os
import re
import time
from dataclasses import dataclass
from typing import Literal

import httpx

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
MAX_RETRY_WAIT = 5.0  # seconds; longer Retry-After asks are capped

Fit = Literal["synced", "approx"]


def user_agent() -> str:
    return os.getenv("ENRICH_USER_AGENT") or "karaoke-game/0.1 ( https://github.com/JLCodeSource/karaoke-game )"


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
class LyricsFound:
    kind: Literal["synced", "plain"]
    fit: Fit
    text: str
    artist: str
    title: str
    duration: float | None


@dataclass(frozen=True)
class ArtFound:
    data: bytes
    mime: str
    release_id: str


def _retry_after(response: httpx.Response) -> float:
    try:
        return min(MAX_RETRY_WAIT, max(0.0, float(response.headers.get("retry-after", "2"))))
    except ValueError:
        return 2.0


async def _get_json(client: httpx.AsyncClient, url: str, params: dict[str, str]) -> JSONValue:
    """The JSON answer, or None. A 503 (MusicBrainz's "slow down") is tried once more after the wait it asks for."""
    for attempt in (1, 2):
        try:
            response = await client.get(url, params=params, headers={"User-Agent": user_agent()}, timeout=TIMEOUT)
        except httpx.HTTPError as err:
            logger.info("lookup %s failed: %s", url, err)
            return None
        if response.status_code != 503 or attempt == 2:
            break
        await asyncio.sleep(_retry_after(response))
    if response.status_code != 200:
        logger.info("lookup %s answered %s", url, response.status_code)
        return None
    with contextlib.suppress(ValueError):
        data: JSONValue = response.json()
        return data
    return None


def _objects(value: JSONValue) -> list[JSONObject]:
    """The objects in a JSON list (anything else in it, or a value that is not a list, gives none)."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _number(value: JSONValue, default: float = 0.0) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


async def find_lyrics(client: httpx.AsyncClient, artist: str | None, title: str, duration: float | None) -> LyricsFound | None:
    """The best LRCLIB record for a song: timed if one fits its length, else plain, else None."""
    params = {"track_name": title}
    if artist:
        params["artist_name"] = artist
    records = await _get_json(client, LRCLIB_URL, params)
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
        for record in sorted(usable, key=distance):
            fit = _fit(length(record), duration)
            if fit is None:
                break  # sorted by distance: the rest are further off
            return LyricsFound(
                kind=kind,
                fit=fit,
                text=str(record[field]),
                artist=str(record.get("artistName") or artist or ""),
                title=str(record.get("trackName") or title),
                duration=length(record),
            )
    return None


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


async def find_cover(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    artist: str | None,
    title: str,
    album: str | None,
    duration: float | None,
) -> ArtFound | None:
    """Front cover of a release the recording is on (the tagged album's first), or None."""
    if not artist or duration is None:
        return None  # too many songs share a title, and the length is how a match is checked
    query = f"recording:{lucene_phrase(title)} AND artist:{lucene_phrase(artist)}"
    if album:
        query += f" AND release:{lucene_phrase(album)}"
    await limiter.wait()
    data = await _get_json(client, MUSICBRAINZ_URL, {"query": query, "fmt": "json", "limit": "5"})
    recordings = _objects(data.get("recordings")) if isinstance(data, dict) else []
    releases: list[str] = []
    for rec in sorted(recordings, key=lambda r: -_number(r.get("score"))):
        if _number(rec.get("score")) < MIN_SCORE:
            continue
        length_ms = rec.get("length")
        if isinstance(length_ms, int) and _fit(length_ms / 1000, duration) is None:
            continue
        candidates = _objects(rec.get("releases"))
        if album:
            candidates = sorted(candidates, key=lambda r: str(r.get("title", "")).casefold() != album.casefold())
        releases.extend(str(r["id"]) for r in candidates if r.get("id") and str(r["id"]) not in releases)
    for release in releases[:MAX_RELEASES]:
        try:
            response = await client.get(
                COVER_URL.format(release=release), headers={"User-Agent": user_agent()}, timeout=TIMEOUT
            )
        except httpx.HTTPError as err:
            logger.info("cover lookup failed: %s", err)
            continue
        mime = response.headers.get("content-type", "").split(";")[0].strip()
        if response.status_code == 200 and mime.startswith("image/"):
            return ArtFound(data=response.content, mime=mime, release_id=release)
    return None
