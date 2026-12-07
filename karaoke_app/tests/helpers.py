"""Helpers shared by the API tests."""

import json

from fakes import FakeCatalog, FakeStorage
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.config import ACCOMPANIMENT_BUCKET, MELODY_BUCKET, VOCALS_BUCKET
from shared.schemas.song_package import LyricItem, SongManifest
from store import SongStore


async def add_song(
    store: SongStore, song_id: str, *, lyrics: list[LyricItem] | None = None, stems: tuple[bytes, bytes] | None = None
) -> None:
    """Store a song the way the ingest endpoint would (audio and manifest, optionally lyrics and stems)."""
    await store.put_song(
        song_id, SongManifest(title="Test Tune", artist="Nobody"), b"audio", ".wav", lyrics=lyrics, stems=stems
    )


async def finish(storage: FakeStorage, song_id: str, notes: list[dict[str, float]], *, vocals: bool = True) -> None:
    """Write what the pipeline produces: notes, the accompaniment and (optionally) the vocal stem."""
    await storage.put_bytes(MELODY_BUCKET, f"{song_id}.json", json.dumps(notes).encode())
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{song_id}_high_accompaniment.mp3", b"0123456789")
    if vocals:
        await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", b"voice")


def use_catalog(client: TestClient, catalog: FakeCatalog) -> None:
    """Make the client's app use ``catalog`` (FastAPI dependency override of deps.get_catalog)."""
    import deps  # imported here so this module works before the app module exists

    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[deps.get_catalog] = lambda: catalog


def padded_json(document: object, size: int) -> bytes:
    """``document`` as JSON followed by spaces, exactly ``size`` bytes long."""
    body = json.dumps(document).encode()
    return body + b" " * (size - len(body))
