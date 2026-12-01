"""POST /api/v1/music/import: chosen songs from the music folder go into the catalog like an upload."""

import hashlib
from pathlib import Path

import pytest
from audio_fixtures import synth_wav
from fakes import FakeCatalog, FakePublisher
from fastapi.testclient import TestClient
from helpers import use_catalog
from music_files import PNG, make_wav

from store import SongStore

URL = "/api/v1/music/import"
SOUND = synth_wav(1.0)
LANTERNS = "Invented Band/lanterns.wav"


@pytest.fixture
def music(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "music"
    make_wav(root / LANTERNS, title="Paper Lanterns", artist="The Invented Band", art=PNG, sound=SOUND)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    return root


@pytest.fixture
def catalog(client: TestClient) -> FakeCatalog:
    fake = FakeCatalog()
    use_catalog(client, fake)
    return fake


@pytest.mark.asyncio
async def test_a_song_is_imported_like_an_upload(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore, publisher: FakePublisher
) -> None:
    response = client.post(URL, json={"paths": [LANTERNS]})
    assert response.status_code == 200
    [result] = response.json()["results"]
    assert (result["path"], result["status"], result["reason"]) == (LANTERNS, "imported", None)

    row = catalog.songs[result["song_id"]]
    assert row.source_ref == f"file:{hashlib.sha256((music / LANTERNS).read_bytes()).hexdigest()}"
    assert (row.doc.title, row.doc.artist, row.doc.has_cover) == ("Paper Lanterns", "The Invented Band", True)
    assert await store.get_cover(result["song_id"]) == (PNG, "image/png")
    assert [c.song_id for c in publisher.commands()] == [result["song_id"]], "it goes on to separation and notes"


@pytest.mark.usefixtures("music", "catalog")
def test_another_site_cannot_start_an_import(client: TestClient) -> None:
    response = client.post(URL, json={"paths": [LANTERNS]}, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
