"""Helpers shared by the API tests."""

import json
from collections.abc import Callable
from typing import Any

from fakes import FakeStorage
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.config import ACCOMPANIMENT_BUCKET, MELODY_BUCKET, VOCALS_BUCKET
from shared.schemas.song_package import SongManifest
from store import SongStore


async def add_song(store: SongStore, song_id: str, **kwargs: Any) -> None:
    """Store a song the way the ingest endpoint would (audio and manifest, optionally lyrics and stems)."""
    await store.put_song(song_id, SongManifest(title="Test Tune", artist="Nobody"), b"audio", ".wav", **kwargs)


async def finish(storage: FakeStorage, song_id: str, notes: list[dict[str, float]], *, vocals: bool = True) -> None:
    """Write what the pipeline produces: notes, the accompaniment and (optionally) the vocal stem."""
    await storage.put_bytes(MELODY_BUCKET, f"{song_id}.json", json.dumps(notes).encode())
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{song_id}_accompaniment.mp3", b"0123456789")
    if vocals:
        await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_vocals.mp3", b"voice")


def override(client: TestClient, dependency: Callable[..., Any], value: Any) -> None:
    """Make the client's app use ``value`` for ``dependency`` (FastAPI dependency_overrides)."""
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[dependency] = lambda: value
