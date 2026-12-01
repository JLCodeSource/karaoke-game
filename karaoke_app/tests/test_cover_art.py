"""A song's cover art in object storage: stored beside the audio, served with its sniffed type, removed with the song."""

import asyncio

import pytest
from fakes import FakeCatalog, FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish, use_catalog
from music_files import PNG

from catalog import SongDoc
from settings import get_settings
from shared.schemas.song_package import SongManifest
from shared.utils.minio import MinioClient
from store import SongStore, image_type

SONG = "00000000-0000-4000-8000-0000000000c1"
OTHER = "00000000-0000-4000-8000-0000000000c2"
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + bytes(20)
WEBP = b"RIFF\x1a\x00\x00\x00WEBPVP8 " + bytes(20)


@pytest.mark.parametrize(("data", "kind"), [(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")])
def test_image_type_is_read_from_the_bytes(data: bytes, kind: str) -> None:
    assert image_type(data) == kind


@pytest.mark.parametrize("data", [b"", b"GIF89a....", b"<svg onload=alert(1)>", b"RIFF\x00\x00\x00\x00WAVEfmt "])
def test_anything_else_is_not_an_image(data: bytes) -> None:
    assert image_type(data) is None


@pytest.mark.asyncio
async def test_a_cover_is_stored_read_back_and_removed_with_the_song(store: SongStore) -> None:
    await store.put_song(SONG, SongManifest(title="Paper Lanterns"), b"audio", ".wav")
    assert await store.get_cover(SONG) is None
    await store.put_cover(SONG, PNG)
    assert await store.get_cover(SONG) == (PNG, "image/png")
    await store.delete_song(SONG)
    assert await store.get_cover(SONG) is None


@pytest.mark.asyncio
async def test_bytes_that_are_not_an_image_are_refused(store: SongStore) -> None:
    with pytest.raises(ValueError, match="image"):
        await store.put_cover(SONG, b"<svg onload=alert(1)>")
    assert await store.get_cover(SONG) is None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_a_cover_on_real_storage(minio_storage: MinioClient) -> None:
    """The in-memory storage and MinIO agree: the cover is read back and goes with the song."""
    real = SongStore(minio_storage, get_settings())
    await real.put_song(SONG, SongManifest(title="Paper Lanterns"), b"audio", ".wav")
    await real.put_cover(SONG, PNG)
    assert await real.get_cover(SONG) == (PNG, "image/png")
    await real.delete_song(SONG)
    assert await real.get_cover(SONG) is None
    assert await minio_storage.list_objects(real.settings.source_bucket) == []


# the API: serving the cover, and saying in the song list and the player's song data that there is one ---------------


@pytest.fixture
def covered(client: TestClient, store: SongStore, storage: FakeStorage, melody_notes: list[dict[str, float]]) -> FakeCatalog:
    """A finished song with a cover and one without, in a catalog."""
    catalog = FakeCatalog()
    use_catalog(client, catalog)

    async def seed() -> None:
        for song_id, title, cover in ((SONG, "Paper Lanterns", PNG), (OTHER, "Quiet Orbit", None)):
            await add_song(store, song_id)
            await finish(storage, song_id, melody_notes)
            await catalog.add(song_id, SongDoc(title=title, has_cover=cover is not None), status="completed")
            if cover:
                await store.put_cover(song_id, cover)

    asyncio.run(seed())
    return catalog


@pytest.mark.usefixtures("covered")
def test_the_cover_is_served_as_the_image_it_is(client: TestClient) -> None:
    response = client.get(f"/api/v1/songs/{SONG}/cover")
    assert (response.status_code, response.content, response.headers["content-type"]) == (200, PNG, "image/png")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "max-age" in response.headers["cache-control"]


@pytest.mark.usefixtures("covered")
@pytest.mark.parametrize("song_id", [OTHER, "00000000-0000-4000-8000-0000000000ff", "not-a-song", "..%2Fsecret"])
def test_no_cover_is_a_404(client: TestClient, song_id: str) -> None:
    assert client.get(f"/api/v1/songs/{song_id}/cover").status_code == 404


@pytest.mark.usefixtures("covered")
def test_the_player_is_told_where_the_cover_is(client: TestClient) -> None:
    assert client.get(f"/songs/{SONG}").json()["cover_url"] == f"/api/v1/songs/{SONG}/cover"
    assert client.get(f"/songs/{OTHER}").json()["cover_url"] is None
