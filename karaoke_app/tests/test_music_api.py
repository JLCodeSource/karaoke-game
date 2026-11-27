"""The music folder API: listing with a filter, cover art, and refusing paths outside the folder."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from music_files import PNG, make_flac, make_wav

from enrich import Enricher
from lookups import RateLimiter
from music_scan import MusicScanner


@pytest.fixture
def music(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "music"
    make_wav(root / "Invented Band" / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", art=PNG)
    make_flac(root / "orbit.flac", title="Quiet Orbit", artist="Night Choir", lyrics="[00:01.00]round")
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    return root


@pytest.mark.usefixtures("music")
def test_lists_the_folder_and_filters_it(client: TestClient) -> None:
    body = client.get("/api/v1/music").json()
    assert body["configured"] is True
    assert body["total"] == 2
    assert [f["title"] for f in body["files"]] == ["Quiet Orbit", "Paper Lanterns"], "Night Choir sorts first"
    orbit = body["files"][0]
    assert (orbit["lyrics"], orbit["lyrics_from"], orbit["art_from"]) == ("synced", "embedded", None)
    assert "size" not in orbit
    filtered = client.get("/api/v1/music", params={"q": "invented LANTERNS"}).json()
    assert [f["path"] for f in filtered["files"]] == ["Invented Band/lanterns.wav"]


@pytest.mark.usefixtures("music")
def test_cover_art_and_bad_paths(client: TestClient) -> None:
    art = client.get("/api/v1/music/art", params={"path": "Invented Band/lanterns.wav"})
    assert (art.status_code, art.headers["content-type"], art.content) == (200, "image/png", PNG)
    assert client.get("/api/v1/music/art", params={"path": "orbit.flac"}).status_code == 404
    assert client.get("/api/v1/music/art", params={"path": "../outside.wav"}).status_code == 400
    assert client.get("/api/v1/music/art", params={"path": "missing.wav"}).status_code == 404


def test_without_a_folder(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MUSIC_ROOT", raising=False)
    assert client.get("/api/v1/music").json() == {"configured": False, "total": 0, "files": []}
    assert client.get("/api/v1/music/art", params={"path": "a.wav"}).status_code == 404


@pytest.fixture
def offline_internet(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every enricher gets a fake internet: LRCLIB has timed lyrics, MusicBrainz a release with a cover."""
    import httpx

    import music_routes

    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "lrclib.net":
            return httpx.Response(
                200,
                json=[
                    {
                        "trackName": "Quiet Orbit",
                        "artistName": "Night Choir",
                        "duration": 3.0,
                        "syncedLyrics": "[00:00.50]round\n[00:01.50]and round",
                        "plainLyrics": "x",
                    }
                ],
            )
        if request.url.host == "musicbrainz.org":
            return httpx.Response(
                200, json={"recordings": [{"score": 100, "length": 3000, "releases": [{"id": "r", "title": "x"}]}]}
            )
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    monkeypatch.setattr(music_routes, "_enrichers", {})

    def fake(scanner: MusicScanner, _client: httpx.AsyncClient, _limiter: RateLimiter | None = None) -> Enricher:
        return Enricher(scanner, httpx.AsyncClient(transport=httpx.MockTransport(handle)), RateLimiter(0))

    monkeypatch.setattr(music_routes, "Enricher", fake)
    return calls


@pytest.mark.usefixtures("music")
def test_enrich_fills_the_gaps_and_serves_the_cover(client: TestClient, offline_internet: list[str]) -> None:
    # orbit.flac has timed lyrics already but no art: only the cover is looked for
    body = client.post("/api/v1/music/enrich", json={"path": "orbit.flac"}).json()
    assert body["looked_for"] == ["art"]
    assert body["lyrics"] is None
    assert body["art"]["source"] == "Cover Art Archive"
    cover = client.get(body["art"]["url"])
    assert (cover.status_code, cover.content) == (200, PNG)
    assert offline_internet == ["musicbrainz.org", "coverartarchive.org"]


def test_enrich_finds_timed_lyrics_with_a_preview(
    client: TestClient, offline_internet: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "bare"
    make_wav(root / "orbit.wav", title="Quiet Orbit", artist="Night Choir", art=PNG, seconds=3.0)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    body = client.post("/api/v1/music/enrich", json={"path": "orbit.wav"}).json()
    assert body["looked_for"] == ["lyrics"]
    assert body["lyrics"] == {
        "kind": "synced",
        "fit": "synced",
        "source": "LRCLIB",
        "matched": "Night Choir - Quiet Orbit",
        "lines": 2,
        "preview": ["round", "and round"],
        "has_word_sync": False,
    }
    assert offline_internet == ["lrclib.net"]


WORD_FILE = """version: '1.0'
lines:
- text: round
  start_ms: 500
  end_ms: 1400
  words:
  - text: 'ro'
    start_ms: 500
  - text: und
    start_ms: 900
"""


def test_enrich_says_when_lrclib_has_word_timing(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    import music_routes

    record = {
        "id": 7,
        "trackName": "Quiet Orbit",
        "artistName": "Night Choir",
        "duration": 3.0,
        "hasWordSync": True,
        "syncedLyrics": "[00:00.50]round",
        "plainLyrics": "round",
        "lyricsfile": WORD_FILE,
    }
    monkeypatch.setattr(music_routes, "_enrichers", {})
    monkeypatch.setattr(
        music_routes,
        "Enricher",
        lambda scanner, _c, _l=None: Enricher(
            scanner,
            httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[record]))),
            RateLimiter(0),
        ),
    )
    root = tmp_path / "bare"
    make_wav(root / "orbit.wav", title="Quiet Orbit", artist="Night Choir", art=PNG, seconds=3.0)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    body = client.post("/api/v1/music/enrich", json={"path": "orbit.wav"}).json()
    assert body["lyrics"]["has_word_sync"] is True


@pytest.mark.usefixtures("music", "offline_internet")
def test_enrich_refusals(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.post("/api/v1/music/enrich", json={"path": "../x.wav"}).status_code == 400
    assert client.post("/api/v1/music/enrich", json={"path": "missing.wav"}).status_code == 404
    assert client.get("/api/v1/music/found-art", params={"path": "orbit.flac"}).status_code == 404
    monkeypatch.setenv("ENRICH_ONLINE", "0")
    assert client.post("/api/v1/music/enrich", json={"path": "orbit.flac"}).status_code == 503
