"""verify(): stored files compared with the hashes in the catalog."""

import hashlib
import uuid

import pytest
from fakes import FakeCatalog, FakeStorage

from catalog import SongDoc, StoredFile
from store import SongStore
from verify import verify


def recorded(key: str, data: bytes) -> StoredFile:
    return StoredFile(key=key, sha256=hashlib.sha256(data).hexdigest(), size=len(data))


@pytest.mark.asyncio
async def test_intact_missing_and_changed_files(store: SongStore, storage: FakeStorage) -> None:
    s = store.settings
    catalog = FakeCatalog()
    good, gone, edited = (str(uuid.uuid4()) for _ in range(3))
    storage.objects[(s.source_bucket, f"{good}.mp3")] = b"good audio"
    storage.objects[(s.vocals_bucket, f"{good}_vocals.mp3")] = b"vocals"
    storage.objects[(s.source_bucket, f"{edited}.mp3")] = b"edited audio"
    await catalog.add(
        good,
        SongDoc(
            title="A",
            files={"source": recorded(f"{good}.mp3", b"good audio"), "vocals": recorded(f"{good}_vocals.mp3", b"vocals")},
        ),
    )
    await catalog.add(gone, SongDoc(title="B", files={"source": recorded(f"{gone}.mp3", b"x")}))
    await catalog.add(edited, SongDoc(title="C", files={"source": recorded(f"{edited}.mp3", b"original audio")}))

    report = await verify(store, catalog)  # type: ignore[arg-type]
    assert report.checked == 4
    assert report.missing == [f"{gone} source {gone}.mp3"]
    assert report.changed == [f"{edited} source {edited}.mp3"]
    assert not report.ok


@pytest.mark.asyncio
async def test_nothing_recorded_is_ok(store: SongStore) -> None:
    report = await verify(store, FakeCatalog())  # type: ignore[arg-type]
    assert (report.checked, report.ok) == (0, True)
