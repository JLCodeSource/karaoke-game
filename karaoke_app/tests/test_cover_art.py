"""A song's cover art in object storage: stored beside the audio, served with its sniffed type, removed with the song."""

import pytest
from music_files import PNG

from settings import get_settings
from shared.schemas.song_package import SongManifest
from shared.utils.minio import MinioClient
from store import SongStore, image_type

SONG = "00000000-0000-4000-8000-0000000000c1"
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
