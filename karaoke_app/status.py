"""Per-stage processing status, derived from what exists in MinIO plus the events the services publish.

The objects are the source of truth for "done"; the persisted ``{id}.status.json`` only adds what objects cannot
say: that a stage is running, or that it failed and why.
"""

import json
from typing import Any

from models import SongStatus, SongStatusName, StageState
from store import SongStore


async def read_recorded(store: SongStore, song_id: str) -> dict[str, Any]:
    bucket, key = store.settings.source_bucket, store.status_key(song_id)
    if not await store.storage.object_exists(bucket, key):
        return {"stages": {}, "error": None}
    recorded: dict[str, Any] = json.loads(await store.storage.get_object(bucket, key))
    return recorded


async def compute_status(store: SongStore, song_id: str) -> SongStatus | None:
    """Status of a song, or None when the song does not exist."""
    song = await store.get_song(song_id)
    if song is None:
        return None
    recorded = await read_recorded(store, song_id)
    stages: dict[str, StageState] = {"upload": "complete"}

    separated = await store.has_vocals(song_id) and await store.has_accompaniment(song_id)
    stages["separation"] = "complete" if separated else recorded["stages"].get("separation", "pending")
    stages["melody"] = (
        "complete" if await store.get_melody(song_id) is not None else recorded["stages"].get("melody", "pending")
    )
    stages["lyrics"] = "complete" if song.has_lyrics else "none"

    error = recorded.get("error")
    required = ("separation", "melody")
    overall: SongStatusName
    if any(stages[name] == "error" for name in required):
        overall = "failed"
    elif all(stages[name] == "complete" for name in required):
        overall = "completed"
    elif any(stages[name] in ("processing", "complete") for name in required):
        overall = "processing"
    else:
        overall = "queued"
    done = sum(stages[name] == "complete" for name in required)
    progress = 100 if overall == "completed" else 5 + 45 * done  # upload is 5, each pipeline stage is worth 45
    options: dict[str, StageState] = dict(recorded.get("options", {}))
    options.update(dict.fromkeys(await store.stem_options(song_id), "complete"))
    return SongStatus(
        song_id=song_id,
        status=overall,
        progress=progress,
        stages=stages,
        error=error if overall == "failed" else None,
        options=options,
    )
