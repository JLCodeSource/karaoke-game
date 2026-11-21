"""The music folder API: listing with a filter, cover art, and refusing paths outside the folder."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from music_files import PNG, make_flac, make_wav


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
