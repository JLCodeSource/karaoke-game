"""Enriching a music file: only its gaps are looked up, and results are kept."""

from pathlib import Path

import httpx
import pytest
from music_files import PNG, make_wav

from enrich import Enricher
from lookups import RateLimiter
from music_scan import MusicScanner


def fake_internet(calls: list[str]) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "lrclib.net":
            return httpx.Response(
                200,
                json=[
                    {
                        "trackName": "Paper Lanterns",
                        "artistName": "The Invented Band",
                        "duration": 2.0,
                        "syncedLyrics": "[00:00.50]paper lanterns",
                        "plainLyrics": "paper lanterns",
                    }
                ],
            )
        if request.url.host == "musicbrainz.org":
            return httpx.Response(
                200, json={"recordings": [{"score": 100, "length": 2000, "releases": [{"id": "r1", "title": "x"}]}]}
            )
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handle), follow_redirects=True)


@pytest.mark.asyncio
async def test_a_bare_file_gets_lyrics_and_art_and_the_result_is_kept(tmp_path: Path) -> None:
    make_wav(tmp_path / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band")
    calls: list[str] = []
    enricher = Enricher(MusicScanner(tmp_path), fake_internet(calls), RateLimiter(0))
    found = await enricher.enrich("lanterns.wav")
    assert found is not None
    assert found.looked_for == ["lyrics", "art"]
    assert found.lyrics is not None
    assert (found.lyrics.kind, found.lyrics.fit) == ("synced", "synced")
    assert found.art is not None
    assert found.art.data == PNG
    assert enricher.found_art("lanterns.wav") == found.art
    before = len(calls)
    await enricher.enrich("lanterns.wav")
    assert len(calls) == before, "asked once per file version"


@pytest.mark.asyncio
async def test_what_a_file_already_has_is_not_looked_up(tmp_path: Path) -> None:
    make_wav(tmp_path / "full.wav", title="Paper Lanterns", artist="The Invented Band", synced_lyrics=[("x", 0)], art=PNG)
    calls: list[str] = []
    found = await Enricher(MusicScanner(tmp_path), fake_internet(calls), RateLimiter(0)).enrich("full.wav")
    assert found is not None
    assert (found.looked_for, found.lyrics, found.art, calls) == ([], None, None, [])


@pytest.mark.asyncio
async def test_untimed_lyrics_are_upgraded_only_to_timed_ones(tmp_path: Path) -> None:
    make_wav(tmp_path / "plain.wav", title="Paper Lanterns", artist="The Invented Band", plain_lyrics="words", art=PNG)
    calls: list[str] = []
    found = await Enricher(MusicScanner(tmp_path), fake_internet(calls), RateLimiter(0)).enrich("plain.wav")
    assert found is not None
    assert found.looked_for == ["lyrics"]
    assert found.lyrics is not None
    assert found.lyrics.kind == "synced"
    assert calls == ["lrclib.net"]


@pytest.mark.asyncio
async def test_not_audio_is_none(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("x")
    enricher = Enricher(MusicScanner(tmp_path), fake_internet([]), RateLimiter(0))
    assert await enricher.enrich("notes.txt") is None
    assert await enricher.enrich("missing.wav") is None
    assert enricher.found_art("missing.wav") is None
