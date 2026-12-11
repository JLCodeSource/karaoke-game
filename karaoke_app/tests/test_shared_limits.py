"""Every lookup of one service shares that service's limiter, so together they keep to its rate."""

from pathlib import Path

import httpx

import lookups
import music_folders_routes
import name_finder
from enrich import Enricher
from music_scan import MusicScanner


def test_one_limiter_per_service(tmp_path: Path) -> None:
    enricher = Enricher(MusicScanner(tmp_path), httpx.AsyncClient())
    assert enricher.limiter is lookups.MUSICBRAINZ
    assert name_finder.limiters().musicbrainz is lookups.MUSICBRAINZ
    assert name_finder.limiters().acoustid is lookups.ACOUSTID
    assert music_folders_routes.lrclib_limiter() is lookups.LRCLIB


def test_the_limits_are_the_services_own() -> None:
    assert (lookups.MUSICBRAINZ.interval, lookups.ACOUSTID.interval, lookups.LRCLIB.interval) == (1.1, 0.34, 1.1)
